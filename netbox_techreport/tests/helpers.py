"""Shared test fixtures: NetBox core objects, netbox-lifecycle dates and Tech Reports objects (fully validated)."""

from datetime import date, timedelta

from dcim.models import Device, DeviceRole, DeviceType, Manufacturer, Module, ModuleBay, ModuleType, Platform, Site
from django.apps import apps
from tenancy.models import Contact
from virtualization.models import Cluster, ClusterType, VirtualMachine

from netbox_techreport.models import Alert, EmailServer, ExcludeRule

TODAY = date(2026, 6, 15)
LIFECYCLE = apps.is_installed('netbox_lifecycle')


def days(n):
    """The date n days from TODAY."""
    return TODAY + timedelta(days=n)


def slug(name):
    return name.lower().replace(' ', '-')


def validated(instance, **m2m):
    """full_clean() with the many-to-many values (as the API / forms pass them), save, then assign them."""
    instance._m2m_values = m2m
    instance.full_clean()
    instance.save()
    for name, values in m2m.items():
        getattr(instance, name).set(values)
    instance._m2m_values = {}
    return instance


#
# NetBox core objects
#


def make_manufacturer(name='Cisco'):
    return Manufacturer.objects.get_or_create(slug=slug(name), defaults={'name': name})[0]


def make_platform(name='IOS', manufacturer=None):
    defaults = {'name': name, 'manufacturer': make_manufacturer(manufacturer) if manufacturer else None}
    return Platform.objects.get_or_create(slug=slug(name), defaults=defaults)[0]


def make_device_type(model='ISR 4331', manufacturer='Cisco'):
    return DeviceType.objects.get_or_create(
        slug=slug(model), defaults={'model': model, 'manufacturer': make_manufacturer(manufacturer)}
    )[0]


def make_module_type(model='NIM-ES2-4', manufacturer='Cisco'):
    return ModuleType.objects.get_or_create(model=model, manufacturer=make_manufacturer(manufacturer))[0]


def make_device(name, device_type=None, platform=None, status='active'):
    site = Site.objects.get_or_create(slug='site-1', defaults={'name': 'Site 1'})[0]
    role = DeviceRole.objects.get_or_create(slug='router', defaults={'name': 'Router'})[0]
    return Device.objects.create(
        name=name,
        site=site,
        role=role,
        device_type=device_type or make_device_type(),
        platform=platform,
        status=status,
    )


def make_module(device, module_type=None, bay='Slot 1', status='active'):
    module_bay = ModuleBay.objects.create(device=device, name=bay)
    return Module.objects.create(
        device=device, module_bay=module_bay, module_type=module_type or make_module_type(), status=status
    )


def make_vm(name, platform=None, status='active'):
    cluster_type = ClusterType.objects.get_or_create(slug='vmware', defaults={'name': 'VMware'})[0]
    cluster = Cluster.objects.get_or_create(name='cluster-1', defaults={'type': cluster_type})[0]
    return VirtualMachine.objects.create(name=name, cluster=cluster, platform=platform, status=status)


def make_contact(name='Jane Doe'):
    return Contact.objects.get_or_create(name=name)[0]


#
# netbox-lifecycle
#


def set_eol(hardware_type, end_of_support):
    """Hardware Lifecycle with this End of Support for a DeviceType / ModuleType."""
    from netbox_lifecycle.models import HardwareLifecycle

    lifecycle = HardwareLifecycle(assigned_object=hardware_type, end_of_support=end_of_support)
    lifecycle.save()
    return lifecycle


def add_contract(contract_id, end=None, assignment_end=None, **assigned):
    """A Support Contract ending at `end`, assigned to `assigned` (device / module / virtual_machine)."""
    from netbox_lifecycle.models import SupportContract, SupportContractAssignment, Vendor

    vendor = Vendor.objects.get_or_create(name='Vendor')[0]
    contract = SupportContract.objects.create(vendor=vendor, contract_id=contract_id, end=end)
    return SupportContractAssignment.objects.create(contract=contract, end=assignment_end, **assigned)


#
# Tech Reports objects
#


def make_email_server(name='Mail', **kwargs):
    kwargs.setdefault('email_from', 'noreply-alerts@example.com')
    kwargs.setdefault('server', 'mail.example.com')
    return validated(EmailServer(name=name, **kwargs))


def make_alert(name='FW Alerting', email_settings=None, **kwargs):
    m2m = {field: kwargs.pop(field) for field in list(kwargs) if field in SELECTORS}
    kwargs.setdefault('alert_to', 'person1@example.com,person2@example.com')
    alert = Alert(name=name, email_settings=email_settings or make_email_server(f'{name} mail'), **kwargs)
    return validated(alert, **m2m)


def make_exclude_rule(name='Ignore Lab', requestor=None, **kwargs):
    m2m = {field: kwargs.pop(field) for field in list(kwargs) if field in SELECTORS}
    kwargs.setdefault('reason', 'Devices in lab are using temporary licenses')
    return validated(ExcludeRule(name=name, requestor=requestor or make_contact(), **kwargs), **m2m)


SELECTORS = ('manufacturers', 'platforms', 'device_types', 'devices', 'modules', 'virtual_machines')
