import django_filters
from dcim.models import Device, DeviceType, Manufacturer, Module, Platform
from django.db.models import Q
from netbox.filtersets import NetBoxModelFilterSet
from tenancy.models import Contact
from virtualization.models import VirtualMachine

from .choices import ConnectionSecurityChoices, ReportTypeChoices
from .models import Alert, EmailServer, ExcludeRule


def selector_filter(field_name, model, label):
    return django_filters.ModelMultipleChoiceFilter(
        field_name=field_name, queryset=model.objects.all(), label=f'{label} (ID)'
    )


class EmailServerFilterSet(NetBoxModelFilterSet):
    security = django_filters.MultipleChoiceFilter(choices=ConnectionSecurityChoices)

    class Meta:
        model = EmailServer
        fields = ('id', 'name', 'description', 'email_from', 'server', 'port')

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(
            Q(name__icontains=value)
            | Q(description__icontains=value)
            | Q(server__icontains=value)
            | Q(email_from__icontains=value)
        )


class AlertFilterSet(NetBoxModelFilterSet):
    report_type = django_filters.MultipleChoiceFilter(choices=ReportTypeChoices)
    email_settings_id = django_filters.ModelMultipleChoiceFilter(
        queryset=EmailServer.objects.all(), label='Email settings (ID)'
    )
    manufacturer_id = selector_filter('manufacturers', Manufacturer, 'Manufacturer')
    platform_id = selector_filter('platforms', Platform, 'Platform')
    device_type_id = selector_filter('device_types', DeviceType, 'Device type')
    device_id = selector_filter('devices', Device, 'Device')
    module_id = selector_filter('modules', Module, 'Module')
    virtual_machine_id = selector_filter('virtual_machines', VirtualMachine, 'Virtual machine')

    class Meta:
        model = Alert
        fields = ('id', 'name', 'description', 'expiration_in', 'repeat_warning', 'alert_to')

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(
            Q(name__icontains=value) | Q(description__icontains=value) | Q(alert_to__icontains=value)
        )


class ExcludeRuleFilterSet(NetBoxModelFilterSet):
    requestor_id = django_filters.ModelMultipleChoiceFilter(queryset=Contact.objects.all(), label='Requestor (ID)')
    manufacturer_id = selector_filter('manufacturers', Manufacturer, 'Manufacturer')
    platform_id = selector_filter('platforms', Platform, 'Platform')
    device_type_id = selector_filter('device_types', DeviceType, 'Device type')
    device_id = selector_filter('devices', Device, 'Device')
    module_id = selector_filter('modules', Module, 'Module')
    virtual_machine_id = selector_filter('virtual_machines', VirtualMachine, 'Virtual machine')

    class Meta:
        model = ExcludeRule
        fields = ('id', 'name', 'description', 'reason')

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(Q(name__icontains=value) | Q(description__icontains=value) | Q(reason__icontains=value))
