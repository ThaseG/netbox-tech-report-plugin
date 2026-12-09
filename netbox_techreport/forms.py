from dcim.models import Device, DeviceType, Manufacturer, Module, Platform
from django import forms
from netbox.forms import NetBoxModelBulkEditForm, NetBoxModelFilterSetForm, NetBoxModelForm
from tenancy.models import Contact
from utilities.forms import add_blank_choice
from utilities.forms.fields import (
    CommentField,
    DynamicModelChoiceField,
    DynamicModelMultipleChoiceField,
    JSONField,
    TagFilterField,
)
from utilities.forms.rendering import FieldSet
from utilities.forms.widgets import BulkEditNullBooleanSelect
from virtualization.models import VirtualMachine

from .choices import ConnectionSecurityChoices, ReportTypeChoices
from .models import REPEAT_HINT, SECRET_FIELDS, SELECTOR_FIELDS, Alert, EmailServer, ExcludeRule

COMMON_FIELDS = ('optional', 'description', 'comments', 'tags')
FILTERS_HELP = (
    'At least one filter must be set. All filters set must match (AND); within one filter any of its values '
    'matches (OR).'
)


class M2MValuesFormMixin:
    """
    Hands the submitted many-to-many values to the model's clean() (as `_m2m_values`, like NetBox's API serializer
    does), so the model validates them together with the other fields ("at least one filter").
    """

    m2m_fields = SELECTOR_FIELDS

    def clean(self):
        super().clean()
        cleaned_data = self.cleaned_data
        self.instance._m2m_values = {
            name: list(cleaned_data.get(name) or []) for name in self.m2m_fields if name in cleaned_data
        }
        return cleaned_data


class SelectorForm(M2MValuesFormMixin, NetBoxModelForm):
    """The filter fields shared by Alerts and Exclude Rules."""

    manufacturers = DynamicModelMultipleChoiceField(
        queryset=Manufacturer.objects.all(), required=False, label='Manufacturers', help_text=FILTERS_HELP
    )
    platforms = DynamicModelMultipleChoiceField(queryset=Platform.objects.all(), required=False, label='Platforms')
    device_types = DynamicModelMultipleChoiceField(
        queryset=DeviceType.objects.all(), required=False, label='Device Types'
    )
    devices = DynamicModelMultipleChoiceField(
        queryset=Device.objects.all(),
        required=False,
        label='Devices',
        help_text='Also covers the modules installed in these devices',
    )
    modules = DynamicModelMultipleChoiceField(queryset=Module.objects.all(), required=False, label='Modules')
    virtual_machines = DynamicModelMultipleChoiceField(
        queryset=VirtualMachine.objects.all(), required=False, label='Virtual Machines'
    )
    optional = JSONField(required=False, label='Optional JSON parameters')
    comments = CommentField()


#
# Email Servers
#


class EmailServerForm(NetBoxModelForm):
    security = forms.ChoiceField(
        choices=ConnectionSecurityChoices,
        initial=ConnectionSecurityChoices.NONE,
        label='Connection Security',
        help_text='STARTTLS usually uses port 587, TLS usually uses port 465',
    )
    username = forms.CharField(
        max_length=255,
        required=False,
        widget=forms.PasswordInput(render_value=False),
        label='Email Server Username',
        help_text='Optional. Hidden as a secret: leave empty to keep the current value.',
    )
    password = forms.CharField(
        max_length=255,
        required=False,
        widget=forms.PasswordInput(render_value=False),
        label='Email Server Password',
        help_text='Required when a username is set. Hidden as a secret: leave empty to keep the current value.',
    )
    clear_credentials = forms.BooleanField(required=False, label='Remove username and password')
    optional = JSONField(required=False, label='Optional JSON parameters')
    comments = CommentField()

    fieldsets = (
        FieldSet('name', 'description', name='Email Server'),
        FieldSet('email_from', 'server', 'port', 'security', name='Connection'),
        FieldSet('username', 'password', 'clear_credentials', name='Authentication'),
        FieldSet('optional', 'tags', name='Additional'),
    )

    class Meta:
        model = EmailServer
        fields = ('name', 'email_from', 'server', 'port', 'security', 'username', 'password', *COMMON_FIELDS)

    def clean(self):
        super().clean()
        cleaned_data = self.cleaned_data
        if cleaned_data.get('clear_credentials'):
            for name in SECRET_FIELDS:
                cleaned_data[name] = ''
        elif self.instance.pk:
            # The secrets are never sent to the browser: an empty field keeps the stored value.
            for name in SECRET_FIELDS:
                if not cleaned_data.get(name):
                    cleaned_data[name] = getattr(self.instance, name)
        return cleaned_data


class EmailServerBulkEditForm(NetBoxModelBulkEditForm):
    model = EmailServer
    email_from = forms.EmailField(required=False, label='Email Sender')
    port = forms.IntegerField(min_value=1, max_value=65535, required=False, label='Email Server Port')
    security = forms.ChoiceField(
        choices=add_blank_choice(ConnectionSecurityChoices), required=False, label='Connection Security'
    )
    description = forms.CharField(max_length=200, required=False)
    comments = CommentField()

    fieldsets = (FieldSet('email_from', 'port', 'security', 'description'),)
    nullable_fields = ('description', 'comments')


class EmailServerFilterForm(NetBoxModelFilterSetForm):
    model = EmailServer
    fieldsets = (
        FieldSet('q', 'filter_id', 'tag'),
        FieldSet('security', name='Attributes'),
    )
    security = forms.MultipleChoiceField(choices=ConnectionSecurityChoices, required=False)
    tag = TagFilterField(EmailServer)


#
# Alerts
#


class AlertForm(SelectorForm):
    report_type = forms.ChoiceField(
        choices=ReportTypeChoices,
        initial=ReportTypeChoices.EOL,
        label='Report Type',
        help_text='EoL: End of Support of the hardware lifecycle. Contract: end of the support contract.',
    )
    expiration_in = forms.IntegerField(
        min_value=0,
        max_value=3650,
        initial=25,
        label='Days to Expiration',
        help_text='Alert once the date is this many days away (or has passed)',
    )
    repeat_warning = forms.BooleanField(
        required=False,
        initial=True,
        label='Re-Send alert every day once Days to Expiration is reached',
        help_text=REPEAT_HINT,
    )
    email_settings = DynamicModelChoiceField(queryset=EmailServer.objects.all(), label='Email Settings')
    alert_to = forms.CharField(max_length=1000, label='Email Address/es', help_text='Separate emails with comma')

    fieldsets = (
        FieldSet('name', 'report_type', 'expiration_in', 'repeat_warning', 'description', name='Alert'),
        FieldSet('email_settings', 'alert_to', name='Email'),
        FieldSet(*SELECTOR_FIELDS, name='Filters'),
        FieldSet('optional', 'tags', name='Additional'),
    )

    class Meta:
        model = Alert
        fields = (
            'name',
            'report_type',
            'expiration_in',
            'repeat_warning',
            'email_settings',
            'alert_to',
            *SELECTOR_FIELDS,
            *COMMON_FIELDS,
        )


class AlertBulkEditForm(NetBoxModelBulkEditForm):
    model = Alert
    report_type = forms.ChoiceField(choices=add_blank_choice(ReportTypeChoices), required=False, label='Report Type')
    expiration_in = forms.IntegerField(min_value=0, max_value=3650, required=False, label='Days to Expiration')
    repeat_warning = forms.NullBooleanField(
        required=False, widget=BulkEditNullBooleanSelect(), label='Re-Send alert every day'
    )
    email_settings = DynamicModelChoiceField(queryset=EmailServer.objects.all(), required=False, label='Email Settings')
    description = forms.CharField(max_length=200, required=False)
    comments = CommentField()

    fieldsets = (FieldSet('report_type', 'expiration_in', 'repeat_warning', 'email_settings', 'description'),)
    nullable_fields = ('description', 'comments')


class AlertFilterForm(NetBoxModelFilterSetForm):
    model = Alert
    fieldsets = (
        FieldSet('q', 'filter_id', 'tag'),
        FieldSet('report_type', 'repeat_warning', 'email_settings_id', name='Attributes'),
        FieldSet('manufacturer_id', 'platform_id', 'device_type_id', 'device_id', name='Filters'),
    )
    report_type = forms.MultipleChoiceField(choices=ReportTypeChoices, required=False, label='Report Type')
    repeat_warning = forms.NullBooleanField(
        required=False, widget=BulkEditNullBooleanSelect(), label='Re-Send alert every day'
    )
    email_settings_id = DynamicModelMultipleChoiceField(
        queryset=EmailServer.objects.all(), required=False, label='Email Settings'
    )
    manufacturer_id = DynamicModelMultipleChoiceField(
        queryset=Manufacturer.objects.all(), required=False, label='Manufacturer'
    )
    platform_id = DynamicModelMultipleChoiceField(queryset=Platform.objects.all(), required=False, label='Platform')
    device_type_id = DynamicModelMultipleChoiceField(
        queryset=DeviceType.objects.all(), required=False, label='Device Type'
    )
    device_id = DynamicModelMultipleChoiceField(queryset=Device.objects.all(), required=False, label='Device')
    tag = TagFilterField(Alert)


#
# Exclude Rules
#


class ExcludeRuleForm(SelectorForm):
    requestor = DynamicModelChoiceField(queryset=Contact.objects.all(), label='Requestor')

    fieldsets = (
        FieldSet('name', 'reason', 'requestor', 'description', name='Exclude Rule'),
        FieldSet(*SELECTOR_FIELDS, name='Filters'),
        FieldSet('optional', 'tags', name='Additional'),
    )

    class Meta:
        model = ExcludeRule
        fields = ('name', 'reason', 'requestor', *SELECTOR_FIELDS, *COMMON_FIELDS)


class ExcludeRuleBulkEditForm(NetBoxModelBulkEditForm):
    model = ExcludeRule
    requestor = DynamicModelChoiceField(queryset=Contact.objects.all(), required=False, label='Requestor')
    description = forms.CharField(max_length=200, required=False)
    comments = CommentField()

    fieldsets = (FieldSet('requestor', 'description'),)
    nullable_fields = ('description', 'comments')


class ExcludeRuleFilterForm(NetBoxModelFilterSetForm):
    model = ExcludeRule
    fieldsets = (
        FieldSet('q', 'filter_id', 'tag'),
        FieldSet('requestor_id', name='Attributes'),
        FieldSet('manufacturer_id', 'platform_id', 'device_type_id', 'device_id', name='Filters'),
    )
    requestor_id = DynamicModelMultipleChoiceField(queryset=Contact.objects.all(), required=False, label='Requestor')
    manufacturer_id = DynamicModelMultipleChoiceField(
        queryset=Manufacturer.objects.all(), required=False, label='Manufacturer'
    )
    platform_id = DynamicModelMultipleChoiceField(queryset=Platform.objects.all(), required=False, label='Platform')
    device_type_id = DynamicModelMultipleChoiceField(
        queryset=DeviceType.objects.all(), required=False, label='Device Type'
    )
    device_id = DynamicModelMultipleChoiceField(queryset=Device.objects.all(), required=False, label='Device')
    tag = TagFilterField(ExcludeRule)
