import django_tables2 as tables
from django.utils.html import format_html
from netbox.tables import NetBoxTable, columns

from .choices import STATE_STYLES, ExpirationStateChoices
from .models import Alert, EmailServer, ExcludeRule

STATE_LABELS = {value: label for value, label, *_ in ExpirationStateChoices.CHOICES}
SELECTOR_COLUMNS = ('manufacturers', 'platforms', 'device_types', 'devices', 'modules', 'virtual_machines')


def state_badge(state):
    if not state:
        return '—'
    background, color = STATE_STYLES[state]
    return format_html(
        '<span class="badge" style="background-color: {}; color: {}">{}</span>', background, color, STATE_LABELS[state]
    )


def linked(obj):
    if obj is None:
        return '—'
    url = obj.get_absolute_url() if hasattr(obj, 'get_absolute_url') else None
    return format_html('<a href="{}">{}</a>', url, obj) if url else str(obj)


class EmailServerTable(NetBoxTable):
    name = tables.Column(linkify=True)
    email_from = tables.Column(verbose_name='Email Sender')
    server = tables.Column(verbose_name='Email Server Address')
    port = tables.Column(verbose_name='Port')
    security = columns.ChoiceFieldColumn(verbose_name='Connection Security')
    has_credentials = columns.BooleanColumn(orderable=False, verbose_name='Credentials')
    tags = columns.TagColumn(url_name='plugins:netbox_techreport:emailserver_list')

    class Meta(NetBoxTable.Meta):
        model = EmailServer
        fields = (
            'pk',
            'id',
            'name',
            'email_from',
            'server',
            'port',
            'security',
            'has_credentials',
            'description',
            'comments',
            'tags',
            'created',
            'last_updated',
        )
        default_columns = ('name', 'email_from', 'server', 'port', 'security', 'has_credentials')


class AlertTable(NetBoxTable):
    name = tables.Column(linkify=True)
    report_type = columns.ChoiceFieldColumn(verbose_name='Report Type')
    expiration_in = tables.Column(verbose_name='Days to Expiration')
    repeat_warning = columns.BooleanColumn(verbose_name='Re-Send Daily')
    email_settings = tables.Column(linkify=True, verbose_name='Email Settings')
    alert_to = tables.Column(verbose_name='Email Address/es')
    manufacturers = columns.ManyToManyColumn(linkify_item=True, verbose_name='Manufacturers')
    platforms = columns.ManyToManyColumn(linkify_item=True, verbose_name='Platforms')
    device_types = columns.ManyToManyColumn(linkify_item=True, verbose_name='Device Types')
    devices = columns.ManyToManyColumn(linkify_item=True, verbose_name='Devices')
    modules = columns.ManyToManyColumn(linkify_item=True, verbose_name='Modules')
    virtual_machines = columns.ManyToManyColumn(linkify_item=True, verbose_name='Virtual Machines')
    tags = columns.TagColumn(url_name='plugins:netbox_techreport:alert_list')

    class Meta(NetBoxTable.Meta):
        model = Alert
        fields = (
            'pk',
            'id',
            'name',
            'report_type',
            'expiration_in',
            'repeat_warning',
            'email_settings',
            'alert_to',
            *SELECTOR_COLUMNS,
            'description',
            'comments',
            'tags',
            'created',
            'last_updated',
        )
        default_columns = ('name', 'report_type', 'expiration_in', 'repeat_warning', 'email_settings', 'alert_to')


class ExcludeRuleTable(NetBoxTable):
    name = tables.Column(linkify=True)
    reason = tables.Column(verbose_name='Reason')
    requestor = tables.Column(linkify=True, verbose_name='Requestor')
    manufacturers = columns.ManyToManyColumn(linkify_item=True, verbose_name='Manufacturers')
    platforms = columns.ManyToManyColumn(linkify_item=True, verbose_name='Platforms')
    device_types = columns.ManyToManyColumn(linkify_item=True, verbose_name='Device Types')
    devices = columns.ManyToManyColumn(linkify_item=True, verbose_name='Devices')
    modules = columns.ManyToManyColumn(linkify_item=True, verbose_name='Modules')
    virtual_machines = columns.ManyToManyColumn(linkify_item=True, verbose_name='Virtual Machines')
    tags = columns.TagColumn(url_name='plugins:netbox_techreport:excluderule_list')

    class Meta(NetBoxTable.Meta):
        model = ExcludeRule
        fields = (
            'pk',
            'id',
            'name',
            'reason',
            'requestor',
            *SELECTOR_COLUMNS,
            'description',
            'comments',
            'tags',
            'created',
            'last_updated',
        )
        default_columns = ('name', 'reason', 'requestor', 'manufacturers', 'device_types', 'devices')


class ExpirationTable(tables.Table):
    """The Expirations report (and the matching items of an Alert / Exclude Rule): a list of ReportItems."""

    object = tables.Column(empty_values=(), verbose_name='Object')
    item_type = tables.Column(empty_values=(), verbose_name='Type')
    parent = tables.Column(empty_values=(), verbose_name='Parent Device')
    manufacturer = tables.Column(empty_values=(), verbose_name='Manufacturer')
    model = tables.Column(empty_values=(), verbose_name='Model')
    platform = tables.Column(empty_values=(), verbose_name='Platform')
    status = tables.Column(empty_values=(), verbose_name='Status')
    date = tables.Column(empty_values=(), verbose_name='Date')
    days = tables.Column(empty_values=(), verbose_name='Days Left')
    state = tables.Column(empty_values=(), verbose_name='Expiration')
    source = tables.Column(empty_values=(), verbose_name='Source')

    class Meta:
        orderable = False
        template_name = 'django_tables2/bootstrap5.html'
        attrs = {'class': 'table table-hover'}

    def render_object(self, record):
        return linked(record.obj)

    def render_item_type(self, record):
        return record.item_type_label

    def render_parent(self, record):
        return linked(record.parent)

    def render_manufacturer(self, record):
        return linked(record.manufacturer)

    def render_model(self, record):
        return linked(record.model)

    def render_platform(self, record):
        return linked(record.platform)

    def render_status(self, record):
        return format_html(
            '<span class="badge text-bg-{}">{}</span>', record.obj.get_status_color(), record.obj.get_status_display()
        )

    def render_date(self, record):
        return record.date.isoformat() if record.date else '—'

    def render_days(self, record):
        return record.days if record.days is not None else '—'

    def render_state(self, record):
        return state_badge(record.state)

    def render_source(self, record):
        return linked(record.source)
