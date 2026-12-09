import csv
from urllib.parse import urlencode

from django.http import HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.html import format_html, format_html_join
from django.views.generic import View
from django_tables2 import RequestConfig
from netbox.views import generic
from utilities.views import ContentTypePermissionRequiredMixin, register_model_view

from . import filtersets, forms, models, tables
from .choices import STATE_STYLES, ConnectionSecurityChoices, ExpirationStateChoices, ReportTypeChoices
from .expirations import build_report, items_covered_by, lifecycle_installed, rule_objects
from .models import SECRET_MASK, SELECTOR_FIELDS

DETAIL_TEMPLATE = 'netbox_techreport/object_detail.html'
DECOMMISSIONING_NOTE = (
    'Devices, modules and virtual machines with status Decommissioning are excluded from this report and from alerting.'
)
EXCLUDE_NOTE = 'Be aware that all exclude rules are also affecting alerting rules!'
REPORT_TYPE_LABELS = {value: label for value, label, *_ in ReportTypeChoices.CHOICES}
STATE_LABELS = {value: label for value, label, *_ in ExpirationStateChoices.CHOICES}
STATE_ICONS = {
    ExpirationStateChoices.EXPIRED: 'mdi-alert-octagon',
    ExpirationStateChoices.DAYS_10: 'mdi-clock-alert',
    ExpirationStateChoices.DAYS_30: 'mdi-clock-alert-outline',
    ExpirationStateChoices.DAYS_60: 'mdi-clock-outline',
    ExpirationStateChoices.NOT_SOON: 'mdi-check-decagram',
}


#
# Rendering helpers for the shared detail template
#


def yes_no(value):
    icon, css = ('mdi-check-bold', 'text-success') if value else ('mdi-close-thick', 'text-danger')
    return format_html('<span class="{}"><i class="mdi {}"></i></span>', css, icon)


def link(obj):
    return format_html('<a href="{}">{}</a>', obj.get_absolute_url(), obj) if obj else None


def links(objects):
    objects = list(objects)
    if not objects:
        return None
    return format_html_join(', ', '<a href="{}">{}</a>', ((o.get_absolute_url(), o) for o in objects))


def badge(choice_set, value):
    if value in (None, ''):
        return None
    labels = {item[0]: item[1] for item in choice_set.CHOICES}
    color = choice_set.colors.get(value, 'gray')
    return format_html('<span class="badge text-bg-{}">{}</span>', color, labels.get(value, value))


def secret(value):
    return format_html('<code>{}</code>', SECRET_MASK) if value else None


def common_rows(instance):
    return [('Name', instance.name), ('Description', instance.description)]


def selector_section(obj):
    return (
        'Filters (all set must match)',
        [
            ('Manufacturers', links(obj.manufacturers.all())),
            ('Platforms', links(obj.platforms.all())),
            ('Device Types', links(obj.device_types.all())),
            ('Devices', links(obj.devices.all())),
            ('Modules', links(obj.modules.all())),
            ('Virtual Machines', links(obj.virtual_machines.all())),
        ],
    )


def paginated(request, table, per_page=25):
    RequestConfig(request, paginate={'per_page': per_page}).configure(table)
    return table


class DetailView(generic.ObjectView):
    template_name = DETAIL_TEMPLATE
    notes = ()

    def get_sections(self, instance):
        return []

    def get_related(self, request, instance):
        return None, None

    def get_extra_context(self, request, instance):
        title, table = self.get_related(request, instance)
        return {
            'sections': self.get_sections(instance),
            'related_title': title,
            'related_table': table,
            'notes': self.notes,
        }


def standard_views(model, table, filterset, filterset_form, form, bulk_edit_form, queryset=None, edit_template=None):
    """Register the list, add / edit, delete, bulk edit and bulk delete views of `model`."""
    queryset = queryset if queryset is not None else model.objects.all()
    name = model.__name__
    attrs = {'queryset': queryset, 'table': table, 'filterset': filterset}
    register_model_view(model, 'list', path='', detail=False)(
        type(f'{name}ListView', (generic.ObjectListView,), {**attrs, 'filterset_form': filterset_form})
    )
    edit_attrs = {'queryset': model.objects.all(), 'form': form}
    if edit_template:
        edit_attrs['template_name'] = edit_template
    edit_view = type(f'{name}EditView', (generic.ObjectEditView,), edit_attrs)
    register_model_view(model, 'add', detail=False)(edit_view)
    register_model_view(model, 'edit')(edit_view)
    register_model_view(model, 'delete')(
        type(f'{name}DeleteView', (generic.ObjectDeleteView,), {'queryset': model.objects.all()})
    )
    register_model_view(model, 'bulk_edit', path='edit', detail=False)(
        type(f'{name}BulkEditView', (generic.BulkEditView,), {**attrs, 'form': bulk_edit_form})
    )
    register_model_view(model, 'bulk_delete', path='delete', detail=False)(
        type(f'{name}BulkDeleteView', (generic.BulkDeleteView,), attrs)
    )


#
# Email Servers
#


@register_model_view(models.EmailServer)
class EmailServerView(DetailView):
    queryset = models.EmailServer.objects.all()

    def get_sections(self, obj):
        return [
            ('Email Server', common_rows(obj)),
            (
                'Connection',
                [
                    ('Email Sender', obj.email_from),
                    ('Email Server Address', obj.server),
                    ('Email Server Port', obj.port),
                    ('Connection Security', badge(ConnectionSecurityChoices, obj.security)),
                ],
            ),
            (
                'Authentication',
                [('Email Server Username', secret(obj.username)), ('Email Server Password', secret(obj.password))],
            ),
        ]

    def get_related(self, request, obj):
        alerts = obj.alerts.restrict(request.user, 'view')
        return 'Alerts', tables.AlertTable(alerts, exclude=('pk', 'email_settings'), orderable=False)


standard_views(
    models.EmailServer,
    tables.EmailServerTable,
    filtersets.EmailServerFilterSet,
    forms.EmailServerFilterForm,
    forms.EmailServerForm,
    forms.EmailServerBulkEditForm,
    queryset=models.EmailServer.objects.prefetch_related('tags'),
)


#
# Alerts
#

ALERT_QUERYSET = models.Alert.objects.select_related('email_settings').prefetch_related(*SELECTOR_FIELDS)


@register_model_view(models.Alert)
class AlertView(DetailView):
    queryset = ALERT_QUERYSET

    def get_sections(self, obj):
        return [
            (
                'Alert',
                [
                    *common_rows(obj),
                    ('Report Type', badge(ReportTypeChoices, obj.report_type)),
                    ('Days to Expiration', obj.expiration_in),
                    ('Re-Send alert every day', yes_no(obj.repeat_warning)),
                ],
            ),
            ('Email', [('Email Settings', link(obj.email_settings)), ('Email Address/es', obj.alert_to)]),
            selector_section(obj),
        ]

    def get_related(self, request, obj):
        report = build_report(obj.report_type, user=request.user)
        items = items_covered_by(obj, report.items)
        title = (
            f"Covered items in today's {REPORT_TYPE_LABELS[obj.report_type]} report — alerting at "
            f'{obj.expiration_in} days or less'
        )
        return title, paginated(request, tables.ExpirationTable(items))


standard_views(
    models.Alert,
    tables.AlertTable,
    filtersets.AlertFilterSet,
    forms.AlertFilterForm,
    forms.AlertForm,
    forms.AlertBulkEditForm,
    queryset=ALERT_QUERYSET.prefetch_related('tags'),
)


#
# Exclude Rules
#

EXCLUDE_QUERYSET = models.ExcludeRule.objects.select_related('requestor').prefetch_related(*SELECTOR_FIELDS)


@register_model_view(models.ExcludeRule)
class ExcludeRuleView(DetailView):
    queryset = EXCLUDE_QUERYSET
    notes = (EXCLUDE_NOTE,)

    def get_sections(self, obj):
        return [
            ('Exclude Rule', [*common_rows(obj), ('Reason', obj.reason), ('Requestor', link(obj.requestor))]),
            selector_section(obj),
        ]

    def get_related(self, request, obj):
        table = tables.ExpirationTable(rule_objects(obj, request.user), exclude=('date', 'days', 'state', 'source'))
        return 'Excluded items', paginated(request, table)


standard_views(
    models.ExcludeRule,
    tables.ExcludeRuleTable,
    filtersets.ExcludeRuleFilterSet,
    forms.ExcludeRuleFilterForm,
    forms.ExcludeRuleForm,
    forms.ExcludeRuleBulkEditForm,
    queryset=EXCLUDE_QUERYSET.prefetch_related('tags'),
    edit_template='netbox_techreport/excluderule_edit.html',
)


#
# Reports
#

CSV_COLUMNS = (
    'Type',
    'Object',
    'Parent Device',
    'Manufacturer',
    'Model',
    'Platform',
    'Status',
    'Date',
    'Days Left',
    'Expiration',
)


def csv_response(report):
    response = HttpResponse(content_type='text/csv')
    filename = f'techreport-expirations-{report.report_type}-{report.today.isoformat()}.csv'
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    writer = csv.writer(response)
    writer.writerow(CSV_COLUMNS)
    for item in report.items:
        writer.writerow(
            (
                item.item_type_label,
                str(item.obj),
                str(item.parent or ''),
                str(item.manufacturer or ''),
                str(item.model or ''),
                str(item.platform or ''),
                item.obj.get_status_display(),
                item.date.isoformat() if item.date else '',
                '' if item.days is None else item.days,
                STATE_LABELS[item.state],
            )
        )
    return response


class ExpirationReportView(ContentTypePermissionRequiredMixin, View):
    """
    The Expirations report (data-model.txt "1) Reports"): an EoL / Contract menu on top, five summary counters, then
    every item sorted by criticality. Clicking a counter narrows the table to that bucket (?state=...); ?export=csv
    downloads the (narrowed) table.
    """

    template_name = 'netbox_techreport/expirations.html'

    def get_required_permission(self):
        return 'dcim.view_device'

    def get(self, request):
        report_type = request.GET.get('type')
        if report_type not in ReportTypeChoices.values():
            report_type = ReportTypeChoices.EOL
        state = request.GET.get('state')
        if state not in ExpirationStateChoices.values():
            state = None

        report = build_report(report_type, user=request.user)
        counts = report.counts
        if state:
            report.items = [item for item in report.items if item.state == state]
        if request.GET.get('export') == 'csv':
            return csv_response(report)

        base_url = reverse('plugins:netbox_techreport:expirations')

        def url(**params):
            return f'{base_url}?{urlencode({key: value for key, value in params.items() if value})}'

        cards = []
        for key, label, *_ in ExpirationStateChoices.CHOICES:
            background, _text = STATE_STYLES[key]
            cards.append(
                {
                    'label': label,
                    'color': background,
                    'icon': STATE_ICONS[key],
                    'count': counts[key],
                    'active': key == state,
                    # Clicking the active card clears the bucket filter again.
                    'url': url(type=report_type, state=None if key == state else key),
                }
            )
        report_types = [
            {'label': label, 'active': value == report_type, 'url': url(type=value, state=state)}
            for value, label, *_ in ReportTypeChoices.CHOICES
        ]

        return render(
            request,
            self.template_name,
            {
                'report': report,
                'report_label': REPORT_TYPE_LABELS[report_type],
                'report_types': report_types,
                'cards': cards,
                'state_label': STATE_LABELS.get(state),
                'clear_state_url': url(type=report_type),
                'export_url': url(type=report_type, state=state, export='csv'),
                'table': paginated(request, tables.ExpirationTable(report.items), per_page=50),
                'lifecycle_installed': lifecycle_installed(),
                'decommissioning_note': DECOMMISSIONING_NOTE,
            },
        )
