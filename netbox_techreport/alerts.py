"""
The nightly alert run (data-model.txt: "report will make a snapshot minute after midnight and send a webhook in
case any rule matches"). Each Alert is evaluated against today's report of its Report Type; when it matches items,
its webhook event fires once, for all of them (events.fire_alert).
"""

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .events import fire_alert
from .expirations import alert_items, build_report
from .models import SELECTOR_FIELDS, Alert, AlertDelivery


def items_to_send(alert, items, today):
    """
    The matching items to send now. "Re-Send alert every day" enabled: all of them. Disabled: only those not sent
    before. Either way an item that no longer matches (decommissioned, date moved beyond Days to Expiration, rule no
    longer covers it, excluded) is forgotten, so it is sent again if it matches later.
    """
    deliveries = AlertDelivery.objects.filter(alert=alert)
    if alert.repeat_warning:
        deliveries.delete()
        return items

    current = {item.key for item in items}
    sent = set(deliveries.values_list('item_type', 'object_id'))
    stale = sent - current
    if stale:
        condition = Q()
        for item_type, object_id in stale:
            condition |= Q(item_type=item_type, object_id=object_id)
        deliveries.filter(condition).delete()

    new = [item for item in items if item.key not in sent]
    AlertDelivery.objects.bulk_create(
        AlertDelivery(alert=alert, item_type=item.item_type, object_id=item.obj.pk, sent=today) for item in new
    )
    return new


def run_alerts(today=None):
    """Evaluate every Alert; returns a summary (stored as the job's data)."""
    today = today or timezone.localdate()
    reports = {}
    results = []
    alerts = Alert.objects.select_related('email_settings').prefetch_related(*SELECTOR_FIELDS)
    for alert in alerts:
        if alert.report_type not in reports:
            reports[alert.report_type] = build_report(alert.report_type, today)
        items = alert_items(alert, reports[alert.report_type])
        with transaction.atomic():
            to_send = items_to_send(alert, items, today)
            if to_send:
                fire_alert(alert, to_send, today)
        results.append({'id': alert.pk, 'alert': alert.name, 'matching': len(items), 'sent': len(to_send)})
    return {'report_date': today.isoformat(), 'alerts': results}
