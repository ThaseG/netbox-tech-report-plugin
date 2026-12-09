from datetime import datetime
from unittest import mock, skipUnless
from zoneinfo import ZoneInfo

from django.test import TestCase
from extras.models import JournalEntry
from netbox.registry import registry

from netbox_techreport.alerts import run_alerts
from netbox_techreport.events import ALERT_TRIGGERED
from netbox_techreport.jobs import ExpirationAlertJob, next_run_at
from netbox_techreport.models import AlertDelivery

from .helpers import (
    LIFECYCLE,
    TODAY,
    days,
    make_alert,
    make_device,
    make_device_type,
    make_email_server,
    make_exclude_rule,
    make_manufacturer,
    set_eol,
)


class JobScheduleTestCase(TestCase):
    def test_registered(self):
        self.assertIn(ExpirationAlertJob, registry['system_jobs'])
        self.assertEqual(registry['system_jobs'][ExpirationAlertJob], {'interval': 24 * 60})
        self.assertIn(ALERT_TRIGGERED, registry['event_types'])

    def test_next_run_at(self):
        def at(day, hour, minute, second=0):
            return datetime(2026, 6, day, hour, minute, second, tzinfo=ZoneInfo('UTC'))

        self.assertEqual(next_run_at(at(15, 0, 0, 30)), at(15, 0, 1))
        self.assertEqual(next_run_at(at(15, 0, 1)), at(16, 0, 1))
        self.assertEqual(next_run_at(at(15, 13, 0)), at(16, 0, 1))


@skipUnless(LIFECYCLE, 'netbox-lifecycle is not installed')
@mock.patch('extras.events.flush_events')
class RunAlertsTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.cisco = make_manufacturer('Cisco')
        cls.isr = make_device_type('ISR 4331', 'Cisco')
        cls.lifecycle = set_eol(cls.isr, days(20))
        cls.r1 = make_device('r1', device_type=cls.isr)
        cls.r2 = make_device('r2', device_type=cls.isr)
        cls.mail = make_email_server()

    def alert(self, **kwargs):
        kwargs.setdefault('manufacturers', [self.cisco])
        return make_alert(email_settings=self.mail, **kwargs)

    def fired(self, flush_events):
        """{alert id: [item names]} of every event fired so far."""
        result = {}
        for call in flush_events.call_args_list:
            (event,) = call.args[0]
            self.assertEqual(event['event_type'], ALERT_TRIGGERED)
            result.setdefault(event['data']['id'], []).append(sorted(i['name'] for i in event['data']['items']))
        return result

    def test_payload(self, flush_events):
        alert = self.alert(expiration_in=25)
        with mock.patch('netbox_techreport.events.get_plugin_config', return_value='https://netbox.example.com/'):
            summary = run_alerts(TODAY)
        self.assertEqual(summary['alerts'], [{'id': alert.pk, 'alert': alert.name, 'matching': 2, 'sent': 2}])
        (event,) = flush_events.call_args.args[0]
        data = event['data']
        self.assertEqual(event['object'], alert)
        self.assertEqual(data['id'], alert.pk)
        self.assertEqual(data['alert_to'], alert.alert_to)
        self.assertEqual(data['report_type']['value'], 'eol')
        self.assertEqual(data['email_settings']['id'], self.mail.pk)
        self.assertNotIn('password', data['email_settings'])
        self.assertEqual(data['report_date'], TODAY.isoformat())
        item = data['items'][0]
        self.assertEqual(item['type'], 'device')
        self.assertEqual(item['url'], f'https://netbox.example.com/dcim/devices/{item["id"]}/')
        self.assertEqual((item['date'], item['days_left'], item['state']), (days(20).isoformat(), 20, 'in-30-days'))
        self.assertEqual(item['manufacturer']['name'], 'Cisco')
        self.assertEqual(JournalEntry.objects.filter(assigned_object_id=alert.pk).count(), 1)

    def test_not_due_yet(self, flush_events):
        self.alert(expiration_in=19)
        self.assertEqual(run_alerts(TODAY)['alerts'][0]['sent'], 0)
        flush_events.assert_not_called()

    def test_repeat_every_day(self, flush_events):
        alert = self.alert(repeat_warning=True)
        run_alerts(TODAY)
        run_alerts(days(1))
        self.assertEqual(self.fired(flush_events), {alert.pk: [['r1', 'r2'], ['r1', 'r2']]})
        self.assertFalse(AlertDelivery.objects.exists())

    def test_send_once(self, flush_events):
        alert = self.alert(repeat_warning=False)
        run_alerts(TODAY)
        run_alerts(days(1))
        self.assertEqual(self.fired(flush_events), {alert.pk: [['r1', 'r2']]})
        self.assertEqual(AlertDelivery.objects.filter(alert=alert).count(), 2)

        # A new item is sent on its own.
        make_device('r3', device_type=self.isr)
        run_alerts(days(2))
        self.assertEqual(self.fired(flush_events)[alert.pk][-1], ['r3'])

    def test_send_once_reset_by_decommissioning(self, flush_events):
        alert = self.alert(repeat_warning=False)
        run_alerts(TODAY)
        self.r1.status = 'decommissioning'
        self.r1.save()
        run_alerts(days(1))  # r1 no longer matches: forgotten
        self.r1.status = 'active'
        self.r1.save()
        run_alerts(days(2))
        self.assertEqual(self.fired(flush_events), {alert.pk: [['r1', 'r2'], ['r1']]})

    def test_send_once_reset_by_date_and_exclude_rule(self, flush_events):
        alert = self.alert(repeat_warning=False)
        run_alerts(TODAY)
        self.lifecycle.end_of_support = days(200)  # moves beyond Days to Expiration
        self.lifecycle.save()
        run_alerts(days(1))
        self.assertFalse(AlertDelivery.objects.filter(alert=alert).exists())
        self.lifecycle.end_of_support = days(20)
        self.lifecycle.save()
        rule = make_exclude_rule(devices=[self.r2])
        run_alerts(days(2))
        rule.delete()
        run_alerts(days(3))
        self.assertEqual(self.fired(flush_events), {alert.pk: [['r1', 'r2'], ['r1'], ['r2']]})

    def test_exclude_rule_stops_alert(self, flush_events):
        self.alert()
        make_exclude_rule(manufacturers=[self.cisco])
        self.assertEqual(run_alerts(TODAY)['alerts'][0]['matching'], 0)
        flush_events.assert_not_called()

    def test_contract_alert(self, flush_events):
        from .helpers import add_contract

        alert = self.alert(report_type='contract', expiration_in=10)
        add_contract('C-1', end=days(10), device=self.r1)
        add_contract('C-2', end=days(11), device=self.r2)
        run_alerts(TODAY)
        self.assertEqual(self.fired(flush_events), {alert.pk: [['r1']]})

    def test_job_run(self, flush_events):
        from core.models import Job

        self.alert()
        job = Job.objects.create(name=ExpirationAlertJob.name, job_id='00000000-0000-0000-0000-000000000001')
        with mock.patch('netbox_techreport.jobs.timezone.localdate', return_value=TODAY):
            ExpirationAlertJob(job).run()
        self.assertEqual(job.data['report_date'], TODAY.isoformat())
        self.assertEqual(job.data['alerts'][0]['sent'], 2)
