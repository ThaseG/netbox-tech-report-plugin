"""
Every web page of the plugin, rendered against data that exercises its columns (Django's test client re-raises any
exception a view throws, so a broken page fails with its traceback), plus the behaviour of the edit forms.

Generic on purpose: every URL in netbox_techreport/urls.py is requested for every object of its model, and every
list is rendered with ALL its columns switched on and as both CSV exports.
"""

from unittest import skipUnless

from django.test import TestCase
from django.urls import URLPattern, URLResolver, reverse
from django.utils import timezone
from users.models import User

from netbox_techreport import tables, urls
from netbox_techreport.models import Alert, EmailServer, ExcludeRule

from .helpers import (
    LIFECYCLE,
    add_contract,
    make_alert,
    make_contact,
    make_device,
    make_device_type,
    make_email_server,
    make_exclude_rule,
    make_manufacturer,
    make_module,
    make_platform,
    make_vm,
    set_eol,
)

MODELS = {'alert': Alert, 'emailserver': EmailServer, 'excluderule': ExcludeRule}
LISTS = {
    'alert': tables.AlertTable,
    'emailserver': tables.EmailServerTable,
    'excluderule': tables.ExcludeRuleTable,
}


def url_names(patterns):
    for pattern in patterns:
        if isinstance(pattern, URLResolver):
            yield from url_names(pattern.url_patterns)
        elif isinstance(pattern, URLPattern) and pattern.name:
            yield pattern.name


class PagesTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cisco = make_manufacturer('Cisco')
        ios = make_platform('IOS', manufacturer='Cisco')
        isr = make_device_type('ISR 4331', 'Cisco')
        r1 = make_device('r1', device_type=isr, platform=ios)
        module = make_module(r1)
        vm = make_vm('vm1', platform=ios)
        make_device('r2', status='decommissioning')
        if LIFECYCLE:
            today = timezone.localdate()
            set_eol(isr, today.replace(year=today.year + 1))
            add_contract('C-1', end=today, device=r1)
        mail = make_email_server(username='MailSenderAccount', password='MailSenderPassword', security='starttls')
        make_email_server('Relay')
        make_alert(
            'All filters',
            email_settings=mail,
            manufacturers=[cisco],
            platforms=[ios],
            device_types=[isr],
            devices=[r1],
            modules=[module],
            virtual_machines=[vm],
            optional={'owner': 'noc'},
        )
        make_alert('Contracts', email_settings=mail, report_type='contract', repeat_warning=False, devices=[r1])
        make_exclude_rule('Ignore VM', virtual_machines=[vm])

    def setUp(self):
        self.user = User.objects.create_superuser(username='admin', password='x')
        self.client.force_login(self.user)

    def get(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, f'{url}: {response.status_code}')
        return response

    def test_every_url(self):
        for name in url_names(urls.urlpatterns):
            model_name, _, action = name.partition('_')
            if model_name not in MODELS:
                continue
            if action in ('', 'edit', 'changelog', 'journal'):
                for obj in MODELS[model_name].objects.all():
                    self.get(reverse(f'plugins:netbox_techreport:{name}', args=[obj.pk]))
            elif action == 'delete':
                # An Email Server still used by an Alert is protected: NetBox redirects back with an error.
                for obj in MODELS[model_name].objects.all():
                    response = self.client.get(reverse(f'plugins:netbox_techreport:{name}', args=[obj.pk]))
                    in_use = model_name == 'emailserver' and obj.alerts.exists()
                    self.assertEqual(response.status_code, 302 if in_use else 200, obj)
            elif action in ('list', 'add'):
                self.get(reverse(f'plugins:netbox_techreport:{name}'))

    def test_lists_all_columns(self):
        for model_name, table in LISTS.items():
            url = reverse(f'plugins:netbox_techreport:{model_name}_list')
            columns = [name for name in table.Meta.fields if name != 'pk']
            self.user.config.set(f'tables.{table.__name__}.columns', columns, commit=True)
            self.get(url)
            self.get(f'{url}?export=table')
            self.get(f'{url}?export=')

    def test_expirations(self):
        url = reverse('plugins:netbox_techreport:expirations')
        for report_type in ('eol', 'contract', 'bogus'):
            for state in ('', 'expired', 'in-10-days', 'in-30-days', 'in-60-days', 'not-soon'):
                response = self.get(f'{url}?type={report_type}&state={state}')
                self.assertContains(response, 'are excluded from this report and from alerting')
        csv = self.get(f'{url}?type=contract&export=csv')
        self.assertEqual(csv['Content-Type'], 'text/csv')
        if LIFECYCLE:
            lines = csv.content.decode().splitlines()
            self.assertEqual(lines[0].split(',')[0], 'Type')
            self.assertIn('Expiration in 10 days', lines[1])  # r1's contract ends today
            self.assertNotIn('r2', csv.content.decode())  # decommissioning
            self.assertNotIn('vm1', csv.content.decode())  # excluded
            self.assertContains(self.get(url), '1 item hidden by')

    def test_expirations_permission(self):
        self.client.force_login(User.objects.create_user(username='nobody'))
        response = self.client.get(reverse('plugins:netbox_techreport:expirations'))
        self.assertEqual(response.status_code, 403)

    def test_secrets_not_rendered(self):
        mail = EmailServer.objects.get(name='Mail')
        for url in (mail.get_absolute_url(), reverse('plugins:netbox_techreport:emailserver_edit', args=[mail.pk])):
            self.assertNotContains(self.get(url), 'MailSenderPassword')
            self.assertNotContains(self.get(url), 'MailSenderAccount')

    def test_exclude_rule_notes(self):
        rule = ExcludeRule.objects.get()
        note = 'Be aware that all exclude rules are also affecting alerting rules!'
        self.assertContains(self.get(rule.get_absolute_url()), note)
        self.assertContains(self.get(reverse('plugins:netbox_techreport:excluderule_add')), note)


class EmailServerFormTestCase(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser(username='admin', password='x'))
        self.server = make_email_server(username='MailSenderAccount', password='MailSenderPassword')
        self.url = reverse('plugins:netbox_techreport:emailserver_edit', args=[self.server.pk])

    def post(self, **data):
        form = {
            'name': self.server.name,
            'email_from': self.server.email_from,
            'server': self.server.server,
            'port': 25,
            'security': 'none',
            **data,
        }
        return self.client.post(self.url, form)

    def test_empty_secrets_are_kept(self):
        self.assertEqual(self.post(port=2525).status_code, 302)
        self.server.refresh_from_db()
        self.assertEqual(
            (self.server.port, self.server.username, self.server.password),
            (2525, 'MailSenderAccount', 'MailSenderPassword'),
        )

    def test_change_password(self):
        self.assertEqual(self.post(password='New').status_code, 302)
        self.server.refresh_from_db()
        self.assertEqual((self.server.username, self.server.password), ('MailSenderAccount', 'New'))

    def test_clear_credentials(self):
        self.assertEqual(self.post(clear_credentials='on').status_code, 302)
        self.server.refresh_from_db()
        self.assertEqual((self.server.username, self.server.password), ('', ''))

    def test_new_username_requires_password(self):
        server = EmailServer.objects.create(name='Open', email_from='a@example.com', server='relay')
        self.url = reverse('plugins:netbox_techreport:emailserver_edit', args=[server.pk])
        self.server = server
        response = self.post(username='user')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Required when a username is set.')


class AlertFormTestCase(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser(username='admin', password='x'))

    def post(self, **data):
        form = {
            'name': 'FW Alerting',
            'report_type': 'eol',
            'expiration_in': 25,
            'repeat_warning': 'on',
            'email_settings': make_email_server().pk,
            'alert_to': 'person1@example.com',
            **data,
        }
        return self.client.post(reverse('plugins:netbox_techreport:alert_add'), form)

    def test_requires_a_filter(self):
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'At least one of the filters')
        self.assertFalse(Alert.objects.exists())

    def test_create(self):
        response = self.post(manufacturers=[make_manufacturer().pk])
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Alert.objects.get().manufacturers.count(), 1)


@skipUnless(LIFECYCLE, 'netbox-lifecycle is not installed')
class ExcludeRuleFormTestCase(TestCase):
    def test_create(self):
        self.client.force_login(User.objects.create_superuser(username='admin', password='x'))
        response = self.client.post(
            reverse('plugins:netbox_techreport:excluderule_add'),
            {
                'name': 'Ignore Lab',
                'reason': 'Lab',
                'requestor': make_contact().pk,
                'devices': [make_device('lab1').pk],
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(ExcludeRule.objects.get().devices.count(), 1)
