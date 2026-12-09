"""
Expiration report engine (data-model.txt, section "1) Reports"), shared by the Expirations page, the Alert /
Exclude Rule detail pages and the nightly alert job.

Items are the Devices, Modules and Virtual Machines in NetBox, except those in status Decommissioning and those
covered by an Exclude Rule. Their date comes from netbox-lifecycle (https://github.com/DanSheps/netbox-lifecycle):

- EoL:      "End of Support" of the Hardware Lifecycle assigned to the item's Device Type / Module Type.
            Virtual Machines have no hardware lifecycle, so they never have an EoL date.
- Contract: "End" of the item's Support Contract Assignments (the assignment's own end date, else the contract's).
            With several contracts the latest end counts: the item is covered until then. Assignments for a
            license are ignored; an assignment naming a module belongs to that module, not to its device.

Without netbox-lifecycle installed the report is empty.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from dcim.models import Device, DeviceType, Module, ModuleType
from django.apps import apps
from django.contrib.contenttypes.models import ContentType
from django.db.models import Q
from django.utils import timezone
from virtualization.models import VirtualMachine

from .choices import ExpirationStateChoices, ItemTypeChoices, ReportTypeChoices
from .models import SELECTOR_FIELDS

DEVICE = ItemTypeChoices.DEVICE
MODULE = ItemTypeChoices.MODULE
VIRTUAL_MACHINE = ItemTypeChoices.VIRTUAL_MACHINE

# Devices, modules and virtual machines all use this status value.
DECOMMISSIONING = 'decommissioning'

# Upper bound (days left, inclusive) of each "Expiration in N days" bucket; beyond the last: No Expiration Soon.
THRESHOLDS = (
    (10, ExpirationStateChoices.DAYS_10),
    (30, ExpirationStateChoices.DAYS_30),
    (60, ExpirationStateChoices.DAYS_60),
)
STATE_ORDER = {state: index for index, state in enumerate(ExpirationStateChoices.values())}
ITEM_TYPE_LABELS = {value: label for value, label, *_ in ItemTypeChoices.CHOICES}

ITEM_QUERYSETS = {
    DEVICE: lambda: Device.objects.select_related('device_type__manufacturer', 'platform'),
    MODULE: lambda: Module.objects.select_related(
        'module_type__manufacturer', 'module_bay', 'device__platform', 'device__device_type'
    ),
    VIRTUAL_MACHINE: lambda: VirtualMachine.objects.select_related('platform__manufacturer'),
}

# How each rule filter applies to each object type; None: the filter can never match that type. A module is
# matched through its own module type and through its parent device (so a rule for a device also covers the
# modules installed in it), a virtual machine's manufacturer is the one of its platform.
SELECTOR_LOOKUPS = {
    'manufacturers': {
        DEVICE: 'device_type__manufacturer__in',
        MODULE: 'module_type__manufacturer__in',
        VIRTUAL_MACHINE: 'platform__manufacturer__in',
    },
    'platforms': {DEVICE: 'platform__in', MODULE: 'device__platform__in', VIRTUAL_MACHINE: 'platform__in'},
    'device_types': {DEVICE: 'device_type__in', MODULE: 'device__device_type__in', VIRTUAL_MACHINE: None},
    'devices': {DEVICE: 'pk__in', MODULE: 'device__in', VIRTUAL_MACHINE: None},
    'modules': {DEVICE: None, MODULE: 'pk__in', VIRTUAL_MACHINE: None},
    'virtual_machines': {DEVICE: None, MODULE: None, VIRTUAL_MACHINE: 'pk__in'},
}


def lifecycle_installed():
    return apps.is_installed('netbox_lifecycle')


def expiration_state(days):
    """The summary bucket for an item `days` away from its date (None: no date)."""
    if days is None:
        return ExpirationStateChoices.NOT_SOON
    if days < 0:
        return ExpirationStateChoices.EXPIRED
    for limit, state in THRESHOLDS:
        if days <= limit:
            return state
    return ExpirationStateChoices.NOT_SOON


@dataclass
class ReportItem:
    item_type: str
    obj: object
    date: date | None = None
    source: object | None = None  # the Hardware Lifecycle / Support Contract Assignment the date comes from
    days: int | None = None
    state: str | None = None

    @property
    def key(self):
        return self.item_type, self.obj.pk

    @property
    def item_type_label(self):
        return ITEM_TYPE_LABELS[self.item_type]

    @property
    def parent(self):
        return self.obj.device if self.item_type == MODULE else None

    @property
    def model(self):
        if self.item_type == DEVICE:
            return self.obj.device_type
        if self.item_type == MODULE:
            return self.obj.module_type
        return None

    @property
    def manufacturer(self):
        if self.item_type == VIRTUAL_MACHINE:
            return self.obj.platform.manufacturer if self.obj.platform else None
        return self.model.manufacturer

    @property
    def platform(self):
        return self.obj.device.platform if self.item_type == MODULE else self.obj.platform

    def sort_key(self):
        days = self.days if self.days is not None else math.inf
        return STATE_ORDER.get(self.state, len(STATE_ORDER)), days, self.item_type, str(self.obj)


@dataclass
class Report:
    report_type: str
    today: date
    items: list = field(default_factory=list)
    excluded: int = 0  # items hidden by Exclude Rules

    @property
    def counts(self):
        counts = Counter(item.state for item in self.items)
        return {state: counts.get(state, 0) for state in ExpirationStateChoices.values()}


#
# Rules (Alerts, Exclude Rules)
#


def rule_filters(rule):
    """
    {item type: Q} selecting the items `rule` covers; a type missing from the result is not covered at all.
    Filters are combined with AND, the values of one filter with OR; empty filters are ignored. A rule without
    any filter covers nothing (the models refuse to save one).
    """
    selected = {name: [obj.pk for obj in getattr(rule, name).all()] for name in SELECTOR_FIELDS}
    if not any(selected.values()):
        return {}
    filters = {item_type: Q() for item_type in ITEM_QUERYSETS}
    for name, values in selected.items():
        if not values:
            continue
        for item_type in list(filters):
            lookup = SELECTOR_LOOKUPS[name][item_type]
            if lookup is None:
                del filters[item_type]
            else:
                filters[item_type] &= Q(**{lookup: values})
    return filters


def covered_ids(rules):
    """{item type: set of pks} of the items covered by any of `rules`."""
    ids = {item_type: set() for item_type in ITEM_QUERYSETS}
    for rule in rules:
        for item_type, condition in rule_filters(rule).items():
            model = ITEM_QUERYSETS[item_type]().model
            ids[item_type].update(model.objects.filter(condition).values_list('pk', flat=True))
    return ids


def candidate_querysets(user=None):
    """Every item that can appear in a report: all but Decommissioning, limited to what `user` may view."""
    querysets = {}
    for item_type, queryset in ITEM_QUERYSETS.items():
        queryset = queryset().exclude(status=DECOMMISSIONING)
        if user is not None:
            queryset = queryset.restrict(user, 'view')
        querysets[item_type] = queryset
    return querysets


#
# Dates from netbox-lifecycle
#


def eol_dates():
    """item -> (End of Support, Hardware Lifecycle) via the item's device type / module type."""
    from netbox_lifecycle.models import HardwareLifecycle

    by_type = {}
    for model in (DeviceType, ModuleType):
        object_type = ContentType.objects.get_for_model(model)
        by_type[model] = {
            lifecycle.assigned_object_id: lifecycle
            for lifecycle in HardwareLifecycle.objects.filter(assigned_object_type=object_type)
        }

    def lookup(item):
        if item.item_type == DEVICE:
            lifecycle = by_type[DeviceType].get(item.obj.device_type_id)
        elif item.item_type == MODULE:
            lifecycle = by_type[ModuleType].get(item.obj.module_type_id)
        else:
            lifecycle = None
        return (lifecycle.end_of_support if lifecycle else None), lifecycle

    return lookup


def contract_dates():
    """item -> (latest contract end, Support Contract Assignment) from the item's contract assignments."""
    from netbox_lifecycle.models import SupportContractAssignment

    latest = {}
    assignments = SupportContractAssignment.objects.filter(license__isnull=True).select_related('contract')
    for assignment in assignments:
        if assignment.module_id:
            key = (MODULE, assignment.module_id)
        elif assignment.device_id:
            key = (DEVICE, assignment.device_id)
        elif assignment.virtual_machine_id:
            key = (VIRTUAL_MACHINE, assignment.virtual_machine_id)
        else:
            continue
        end = assignment.end or (assignment.contract.end if assignment.contract else None)
        current_end, current = latest.get(key, (None, None))
        if current is None or (end is not None and (current_end is None or end > current_end)):
            latest[key] = (end, assignment)

    def lookup(item):
        return latest.get(item.key, (None, None))

    return lookup


def date_lookup(report_type):
    return contract_dates() if report_type == ReportTypeChoices.CONTRACT else eol_dates()


#
# Reports
#


def build_items(report_type, querysets, today):
    """ReportItems (with date, days left and bucket) for every object in `querysets`, most critical first."""
    if not lifecycle_installed():
        return []
    lookup = date_lookup(report_type)
    items = []
    for item_type, queryset in querysets.items():
        for obj in queryset:
            item = ReportItem(item_type, obj)
            item.date, item.source = lookup(item)
            item.days = (item.date - today).days if item.date else None
            item.state = expiration_state(item.days)
            items.append(item)
    items.sort(key=ReportItem.sort_key)
    return items


def build_report(report_type, today=None, user=None):
    """The Expirations report: every candidate item not covered by an Exclude Rule."""
    from .models import ExcludeRule

    today = today or timezone.localdate()
    report = Report(report_type=report_type, today=today)
    if not lifecycle_installed():
        return report
    excluded = covered_ids(ExcludeRule.objects.prefetch_related(*SELECTOR_FIELDS))
    querysets = {}
    for item_type, queryset in candidate_querysets(user).items():
        report.excluded += queryset.filter(pk__in=excluded[item_type]).count()
        querysets[item_type] = queryset.exclude(pk__in=excluded[item_type])
    report.items = build_items(report_type, querysets, today)
    return report


def items_covered_by(rule, items):
    """The subset of report `items` that `rule` covers."""
    ids = covered_ids([rule])
    return [item for item in items if item.obj.pk in ids[item.item_type]]


def alert_items(alert, report):
    """The items `alert` fires for: covered by it, with a date at most Days to Expiration away (or passed)."""
    return [
        item
        for item in items_covered_by(alert, report.items)
        if item.days is not None and item.days <= alert.expiration_in
    ]


def rule_objects(rule, user=None):
    """ReportItems (no dates) for every candidate object `rule` covers, e.g. what an Exclude Rule hides."""
    items = []
    for item_type, condition in rule_filters(rule).items():
        queryset = candidate_querysets(user)[item_type].filter(condition)
        items.extend(ReportItem(item_type, obj) for obj in queryset)
    items.sort(key=lambda item: (item.item_type, str(item.obj)))
    return items
