from unittest import mock, skipUnless

from django.test import TestCase

from netbox_techreport.choices import ExpirationStateChoices as State
from netbox_techreport.expirations import (
    alert_items,
    build_report,
    covered_ids,
    expiration_state,
    rule_filters,
    rule_objects,
)
from netbox_techreport.models import ExcludeRule

from .helpers import (
    LIFECYCLE,
    TODAY,
    add_contract,
    days,
    make_alert,
    make_device,
    make_device_type,
    make_exclude_rule,
    make_manufacturer,
    make_module,
    make_module_type,
    make_platform,
    make_vm,
    set_eol,
)


def by_name(report):
    return {str(item.obj) if item.item_type != 'module' else item.obj.module_bay.name: item for item in report.items}


class ExpirationStateTestCase(TestCase):
    def test_buckets(self):
        """data-model.txt: Expired, 10 - 0, 30 - 11, 60 - 31, more than 60 days or no date."""
        expected = {
            -1: State.EXPIRED,
            -400: State.EXPIRED,
            0: State.DAYS_10,
            10: State.DAYS_10,
            11: State.DAYS_30,
            30: State.DAYS_30,
            31: State.DAYS_60,
            60: State.DAYS_60,
            61: State.NOT_SOON,
            None: State.NOT_SOON,
        }
        for value, state in expected.items():
            self.assertEqual(expiration_state(value), state, value)


class RuleFiltersTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.cisco, cls.juniper = make_manufacturer('Cisco'), make_manufacturer('Juniper')
        cls.ios = make_platform('IOS', manufacturer='Cisco')
        cls.fortios = make_platform('FortiOS', manufacturer='Fortinet')
        cls.isr = make_device_type('ISR 4331', 'Cisco')
        cls.mx = make_device_type('MX204', 'Juniper')
        cls.r1 = make_device('r1', device_type=cls.isr, platform=cls.ios)
        cls.r2 = make_device('r2', device_type=cls.isr, platform=cls.fortios)
        cls.r3 = make_device('r3', device_type=cls.mx)
        cls.r1_module = make_module(cls.r1, make_module_type('NIM', 'Cisco'))
        cls.r3_module = make_module(cls.r3, make_module_type('MPC', 'Juniper'))
        cls.vm = make_vm('vm1', platform=cls.ios)

    def covered(self, **filters):
        name = f'rule {ExcludeRule.objects.count()}'
        ids = covered_ids([make_exclude_rule(name, **filters)])
        return {item_type: ids for item_type, ids in ids.items() if ids}

    def test_values_or(self):
        self.assertEqual(
            self.covered(device_types=[self.isr, self.mx]),
            {'device': {self.r1.pk, self.r2.pk, self.r3.pk}, 'module': {self.r1_module.pk, self.r3_module.pk}},
        )

    def test_filters_and(self):
        self.assertEqual(
            self.covered(manufacturers=[self.cisco], platforms=[self.ios]),
            {'device': {self.r1.pk}, 'module': {self.r1_module.pk}, 'virtual-machine': {self.vm.pk}},
        )

    def test_combination_matching_nothing(self):
        """data-model.txt: Juniper + FortiOS is allowed and simply matches nothing."""
        self.assertEqual(self.covered(manufacturers=[self.juniper], platforms=[self.fortios]), {})

    def test_device_covers_its_modules(self):
        self.assertEqual(self.covered(devices=[self.r3]), {'device': {self.r3.pk}, 'module': {self.r3_module.pk}})

    def test_manufacturer_per_type(self):
        """Devices by device type, modules by module type, virtual machines by platform."""
        self.assertEqual(
            self.covered(manufacturers=[self.cisco]),
            {
                'device': {self.r1.pk, self.r2.pk},
                'module': {self.r1_module.pk},
                'virtual-machine': {self.vm.pk},
            },
        )

    def test_type_specific_filters(self):
        self.assertEqual(self.covered(modules=[self.r1_module]), {'module': {self.r1_module.pk}})
        self.assertEqual(self.covered(virtual_machines=[self.vm]), {'virtual-machine': {self.vm.pk}})
        self.assertEqual(
            self.covered(virtual_machines=[self.vm], manufacturers=[self.cisco]), {'virtual-machine': {self.vm.pk}}
        )

    def test_rule_without_filters_covers_nothing(self):
        rule = make_exclude_rule('rule', manufacturers=[self.cisco])
        rule.manufacturers.clear()
        self.assertEqual(rule_filters(rule), {})

    def test_rule_objects_skip_decommissioning(self):
        make_device('r4', device_type=self.mx, status='decommissioning')
        rule = make_exclude_rule('rule', manufacturers=[self.juniper])
        self.assertEqual({str(item.obj) for item in rule_objects(rule) if item.item_type == 'device'}, {'r3'})


@skipUnless(LIFECYCLE, 'netbox-lifecycle is not installed')
class EoLReportTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.isr = make_device_type('ISR 4331', 'Cisco')
        cls.mx = make_device_type('MX204', 'Juniper')
        cls.nim = make_module_type('NIM', 'Cisco')
        set_eol(cls.isr, days(5))
        set_eol(cls.nim, days(-3))
        cls.r1 = make_device('r1', device_type=cls.isr)
        cls.r2 = make_device('r2', device_type=cls.mx)  # no lifecycle
        cls.r3 = make_device('r3', device_type=cls.isr, status='decommissioning')
        cls.module = make_module(cls.r1, cls.nim, bay='Slot 1')
        make_module(cls.r1, cls.nim, bay='Slot 2', status='decommissioning')
        cls.vm = make_vm('vm1')
        make_vm('vm2', status='decommissioning')

    def test_items_and_order(self):
        report = build_report('eol', TODAY)
        # Expired module first, then the device in 5 days, then items without a date.
        self.assertEqual(
            [
                (item.item_type, str(item.obj.name if item.item_type != 'module' else item.obj.module_bay.name))
                for item in report.items
            ],
            [('module', 'Slot 1'), ('device', 'r1'), ('device', 'r2'), ('virtual-machine', 'vm1')],
        )
        items = by_name(report)
        self.assertEqual((items['Slot 1'].days, items['Slot 1'].state), (-3, State.EXPIRED))
        self.assertEqual((items['r1'].date, items['r1'].days, items['r1'].state), (days(5), 5, State.DAYS_10))
        self.assertEqual((items['r2'].date, items['r2'].state), (None, State.NOT_SOON))
        self.assertEqual((items['vm1'].date, items['vm1'].state), (None, State.NOT_SOON))
        self.assertEqual(report.counts[State.EXPIRED], 1)
        self.assertEqual(report.counts[State.NOT_SOON], 2)

    def test_decommissioning_excluded(self):
        names = set(by_name(build_report('eol', TODAY)))
        self.assertNotIn('r3', names)
        self.assertNotIn('Slot 2', names)
        self.assertNotIn('vm2', names)

    def test_exclude_rules(self):
        make_exclude_rule('Ignore r1', devices=[self.r1])
        report = build_report('eol', TODAY)
        self.assertEqual(set(by_name(report)), {'r2', 'vm1'})  # r1 and its module
        self.assertEqual(report.excluded, 2)

    def test_restricted_to_user(self):
        from users.models import User

        user = User.objects.create_user(username='nobody')
        self.assertEqual(build_report('eol', TODAY, user=user).items, [])

    def test_lifecycle_not_installed(self):
        with mock.patch('netbox_techreport.expirations.lifecycle_installed', return_value=False):
            self.assertEqual(build_report('eol', TODAY).items, [])

    def test_alert_items(self):
        alert = make_alert(manufacturers=[make_manufacturer('Cisco')], expiration_in=5)
        report = build_report('eol', TODAY)
        self.assertEqual({str(item.obj) for item in alert_items(alert, report)}, {'r1', str(self.module)})
        alert.expiration_in = 4
        self.assertEqual({str(item.obj) for item in alert_items(alert, report)}, {str(self.module)})


@skipUnless(LIFECYCLE, 'netbox-lifecycle is not installed')
class ContractReportTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.r1 = make_device('r1')
        cls.r2 = make_device('r2')
        cls.module = make_module(cls.r1, bay='Slot 1')
        cls.vm = make_vm('vm1')
        add_contract('C-1', end=days(20), device=cls.r1)
        add_contract('C-2', end=days(45), device=cls.r1)  # latest end counts
        add_contract('C-3', end=days(90), assignment_end=days(-1), device=cls.r2)  # assignment end wins
        add_contract('C-4', end=days(70), device=cls.r1, module=cls.module)  # belongs to the module
        add_contract('C-5', end=days(8), virtual_machine=cls.vm)

    def test_dates(self):
        items = by_name(build_report('contract', TODAY))
        self.assertEqual((items['r1'].date, items['r1'].state), (days(45), State.DAYS_60))
        self.assertEqual(str(items['r1'].source.contract), 'C-2')
        self.assertEqual((items['r2'].date, items['r2'].state), (days(-1), State.EXPIRED))
        self.assertEqual((items['Slot 1'].date, items['Slot 1'].state), (days(70), State.NOT_SOON))
        self.assertEqual((items['vm1'].date, items['vm1'].state), (days(8), State.DAYS_10))

    def test_open_ended_contract(self):
        add_contract('C-6', end=None, device=self.r2)
        self.assertEqual(by_name(build_report('contract', TODAY))['r2'].date, days(-1))
