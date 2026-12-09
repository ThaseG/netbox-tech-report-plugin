"""
Alert webhook (architecture.md, step 3 "alert event + rule ID"): when an Alert matches items in the nightly run,
the custom NetBox event type below fires for that Alert. Attach a Webhook to it with an Event Rule on object type
"Alert"; the Report Agent receives the payload and sends the e-mail.

The payload carries all fields of the Alert (its id first, so the agent can match its cached rule) plus
`report_date` and `items` — the devices, modules and virtual machines to report.

Rule changes (architecture.md, step 1) need no code here: they are NetBox's own "Object created / updated /
deleted" events on Alert (and Email Server) objects, sent by a second Event Rule.
"""

from django.utils.translation import gettext_lazy as _
from netbox.events import EVENT_TYPE_KIND_WARNING, EventType
from netbox.plugins import get_plugin_config

ALERT_TRIGGERED = 'netbox_techreport.alert_triggered'


def register_event_types():
    from netbox.registry import registry

    if ALERT_TRIGGERED not in registry['event_types']:
        EventType(ALERT_TRIGGERED, _('Tech Reports alert triggered'), EVENT_TYPE_KIND_WARNING).register()


def absolute_url(obj):
    base_url = (get_plugin_config('netbox_techreport', 'netbox_url') or '').rstrip('/')
    return f'{base_url}{obj.get_absolute_url()}'


def item_payload(item):
    def named(obj):
        return {'id': obj.pk, 'name': str(obj)} if obj is not None else None

    return {
        'type': item.item_type,
        'id': item.obj.pk,
        'name': str(item.obj),
        'url': absolute_url(item.obj),
        'status': item.obj.status,
        'parent_device': named(item.parent),
        'manufacturer': named(item.manufacturer),
        'model': named(item.model),
        'platform': named(item.platform),
        'date': item.date.isoformat() if item.date else None,
        'days_left': item.days,
        'state': item.state,
    }


def build_payload(alert, items, report_date):
    from .api.serializers import AlertSerializer

    payload = dict(AlertSerializer(alert, context={'request': None}).data)
    payload['report_date'] = report_date.isoformat()
    payload['items'] = [item_payload(item) for item in items]
    return payload


def fire_alert(alert, items, report_date):
    """
    Fire the alert event for `items` through NetBox's events pipeline (Event Rules -> Webhooks / scripts) and
    record it in the Alert's journal. Returns the payload.
    """
    from core.models import ObjectType
    from extras.choices import JournalEntryKindChoices
    from extras.events import EventContext, flush_events
    from extras.models import JournalEntry

    payload = build_payload(alert, items, report_date)
    event = EventContext(
        object_type=ObjectType.objects.get_for_model(alert),
        object_id=alert.pk,
        object=alert,
        event_type=ALERT_TRIGGERED,
        data=payload,
        snapshots={'prechange': None, 'postchange': None},
        user=None,
        username=None,
        request_id=None,
    )
    flush_events([event])

    names = ', '.join(str(item.obj) for item in items[:20])
    more = f' and {len(items) - 20} more' if len(items) > 20 else ''
    JournalEntry.objects.create(
        assigned_object=alert,
        kind=JournalEntryKindChoices.KIND_WARNING,
        comments=f'Alert triggered on {report_date.isoformat()} for {len(items)} item(s): {names}{more}',
    )
    return payload
