from dcim.api.serializers import (
    DeviceSerializer,
    DeviceTypeSerializer,
    ManufacturerSerializer,
    ModuleSerializer,
    PlatformSerializer,
)
from dcim.models import Device, DeviceType, Manufacturer, Module, Platform
from netbox.api.fields import ChoiceField, SerializedPKRelatedField
from netbox.api.serializers import NetBoxModelSerializer
from rest_framework import serializers
from tenancy.api.serializers import ContactSerializer
from virtualization.api.serializers import VirtualMachineSerializer
from virtualization.models import VirtualMachine

from ..choices import ConnectionSecurityChoices, ReportTypeChoices
from ..models import REVEAL_PERMISSION, SECRET_FIELDS, SELECTOR_FIELDS, Alert, EmailServer, ExcludeRule

COMMON_TAIL = ('optional', 'description', 'comments', 'tags', 'custom_fields', 'created', 'last_updated')
HEAD = ('id', 'url', 'display_url', 'display', 'name')
BRIEF = ('id', 'url', 'display', 'name', 'description')


def selector(queryset, serializer):
    return SerializedPKRelatedField(queryset=queryset, serializer=serializer, nested=True, many=True, required=False)


class EmailServerSerializer(NetBoxModelSerializer):
    security = ChoiceField(choices=ConnectionSecurityChoices, required=False)
    # Secrets: write-only, returned only to users holding the "reveal" permission (see to_representation).
    username = serializers.CharField(max_length=255, required=False, allow_blank=True, write_only=True)
    password = serializers.CharField(
        max_length=255, required=False, allow_blank=True, write_only=True, style={'input_type': 'password'}
    )
    has_credentials = serializers.BooleanField(read_only=True)

    class Meta:
        model = EmailServer
        fields = (
            *HEAD,
            'email_from',
            'server',
            'port',
            'security',
            'username',
            'password',
            'has_credentials',
            *COMMON_TAIL,
        )
        brief_fields = (*BRIEF, 'server', 'port')

    def to_representation(self, instance):
        """
        The username and password are returned only in full (non-brief) representations, and only to a user
        holding the custom "reveal" permission on Email Servers (superusers always do) — e.g. the Report Agent's
        API token, which needs them to send mail. Everybody else only sees `has_credentials`.
        """
        data = super().to_representation(instance)
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if 'password' in self.fields and user is not None and user.has_perm(REVEAL_PERMISSION):
            for name in SECRET_FIELDS:
                data[name] = getattr(instance, name)
        return data


class AlertSerializer(NetBoxModelSerializer):
    report_type = ChoiceField(choices=ReportTypeChoices, required=False)
    email_settings = EmailServerSerializer(nested=True)
    manufacturers = selector(Manufacturer.objects.all(), ManufacturerSerializer)
    platforms = selector(Platform.objects.all(), PlatformSerializer)
    device_types = selector(DeviceType.objects.all(), DeviceTypeSerializer)
    devices = selector(Device.objects.all(), DeviceSerializer)
    modules = selector(Module.objects.all(), ModuleSerializer)
    virtual_machines = selector(VirtualMachine.objects.all(), VirtualMachineSerializer)

    class Meta:
        model = Alert
        fields = (
            *HEAD,
            'expiration_in',
            'repeat_warning',
            'email_settings',
            'alert_to',
            'report_type',
            *SELECTOR_FIELDS,
            *COMMON_TAIL,
        )
        brief_fields = (*BRIEF, 'report_type', 'expiration_in')


class ExcludeRuleSerializer(NetBoxModelSerializer):
    requestor = ContactSerializer(nested=True)
    manufacturers = selector(Manufacturer.objects.all(), ManufacturerSerializer)
    platforms = selector(Platform.objects.all(), PlatformSerializer)
    device_types = selector(DeviceType.objects.all(), DeviceTypeSerializer)
    devices = selector(Device.objects.all(), DeviceSerializer)
    modules = selector(Module.objects.all(), ModuleSerializer)
    virtual_machines = selector(VirtualMachine.objects.all(), VirtualMachineSerializer)

    class Meta:
        model = ExcludeRule
        fields = (*HEAD, 'reason', 'requestor', *SELECTOR_FIELDS, *COMMON_TAIL)
        brief_fields = BRIEF
