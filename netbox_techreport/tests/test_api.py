from core.models import ObjectChange, ObjectType
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient
from users.models import ObjectPermission, User

from netbox_techreport.models import SECRET_MASK, EmailServer

from .helpers import make_alert, make_contact, make_device, make_email_server, make_manufacturer


def api_url(name, *args):
    return reverse(f'plugins-api:netbox_techreport-api:{name}', args=args)


class APITestCase(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(User.objects.create_superuser(username='api-admin', password='x'))

    def post(self, name, data):
        return self.client.post(api_url(f'{name}-list'), data, format='json')


class EmailServerAPITestCase(APITestCase):
    def test_create_with_credentials(self):
        response = self.post(
            'emailserver',
            {
                'name': 'Email Server',
                'email_from': 'noreply-alerts@example.com',
                'server': 'mail.example.com',
                'port': 587,
                'security': 'starttls',
                'username': 'MailSenderAccount',
                'password': 'MailSenderPassword',
            },
        )
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertEqual(body['security']['value'], 'starttls')
        self.assertTrue(body['has_credentials'])
        # A superuser holds the "reveal" permission: the Report Agent's token needs the credentials.
        self.assertEqual((body['username'], body['password']), ('MailSenderAccount', 'MailSenderPassword'))

        change = ObjectChange.objects.get(changed_object_id=body['id'], action='create')
        self.assertEqual(change.postchange_data['password'], SECRET_MASK)
        self.assertEqual(change.postchange_data['username'], SECRET_MASK)

    def test_defaults(self):
        response = self.post('emailserver', {'name': 'Relay', 'email_from': 'a@example.com', 'server': '10.11.12.13'})
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual((response.json()['port'], response.json()['security']['value']), (25, 'none'))
        self.assertFalse(response.json()['has_credentials'])

    def test_username_without_password(self):
        response = self.post(
            'emailserver', {'name': 'Mail', 'email_from': 'a@example.com', 'server': 'mail', 'username': 'user'}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('password', response.json())

    def test_port_out_of_range(self):
        response = self.post('emailserver', {'name': 'Mail', 'email_from': 'a@example.com', 'server': 'm', 'port': 0})
        self.assertEqual(response.status_code, 400)

    @override_settings(EXEMPT_VIEW_PERMISSIONS=[], LOGIN_REQUIRED=True)
    def test_secrets_need_reveal_permission(self):
        server = make_email_server(username='MailSenderAccount', password='MailSenderPassword')
        user = User.objects.create_user(username='viewer')
        permission = ObjectPermission.objects.create(name='view email servers', actions=['view'])
        permission.object_types.set([ObjectType.objects.get_for_model(EmailServer)])
        permission.users.add(user)
        client = APIClient()
        client.force_authenticate(user)

        body = client.get(api_url('emailserver-detail', server.pk)).json()
        self.assertTrue(body['has_credentials'])
        self.assertNotIn('username', body)
        self.assertNotIn('password', body)

        permission.actions = ['view', 'reveal']
        permission.save()
        client.force_authenticate(User.objects.get(pk=user.pk))  # fresh permission cache
        body = client.get(api_url('emailserver-detail', server.pk)).json()
        self.assertEqual(body['password'], 'MailSenderPassword')

    def test_brief_never_has_secrets(self):
        server = make_email_server(username='MailSenderAccount', password='MailSenderPassword')
        body = self.client.get(api_url('emailserver-list') + '?brief=1').json()
        self.assertEqual(body['results'][0]['id'], server.pk)
        self.assertNotIn('password', body['results'][0])

    def test_patch_keeps_password(self):
        server = make_email_server(username='MailSenderAccount', password='MailSenderPassword')
        response = self.client.patch(api_url('emailserver-detail', server.pk), {'username': 'Other'}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        server.refresh_from_db()
        self.assertEqual((server.username, server.password), ('Other', 'MailSenderPassword'))

    def test_delete_in_use(self):
        alert = make_alert(manufacturers=[make_manufacturer()])
        response = self.client.delete(api_url('emailserver-detail', alert.email_settings_id))
        self.assertEqual(response.status_code, 409)


class AlertAPITestCase(APITestCase):
    def test_create(self):
        mail = make_email_server()
        cisco = make_manufacturer('Cisco')
        device = make_device('fw1')
        response = self.post(
            'alert',
            {
                'name': 'FW Alerting',
                'email_settings': mail.pk,
                'alert_to': 'person1@example.com, person2@example.com',
                'manufacturers': [cisco.pk],
                'devices': [device.pk],
                'optional': {'source': 'ci'},
            },
        )
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertEqual(body['expiration_in'], 25)
        self.assertTrue(body['repeat_warning'])
        self.assertEqual(body['report_type']['value'], 'eol')
        self.assertEqual(body['alert_to'], 'person1@example.com,person2@example.com')
        self.assertEqual([m['id'] for m in body['manufacturers']], [cisco.pk])
        self.assertEqual([d['id'] for d in body['devices']], [device.pk])
        self.assertEqual(body['email_settings']['id'], mail.pk)
        self.assertNotIn('password', body['email_settings'])

    def test_at_least_one_filter(self):
        response = self.post(
            'alert', {'name': 'FW Alerting', 'email_settings': make_email_server().pk, 'alert_to': 'a@example.com'}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('At least one of the filters', str(response.json()))

    def test_invalid_recipients(self):
        response = self.post(
            'alert',
            {
                'name': 'FW Alerting',
                'email_settings': make_email_server().pk,
                'alert_to': 'person1@example.com;person2@example.com',
                'manufacturers': [make_manufacturer().pk],
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('alert_to', response.json())

    def test_patch_without_filters_keeps_them(self):
        alert = make_alert(manufacturers=[make_manufacturer()])
        response = self.client.patch(api_url('alert-detail', alert.pk), {'expiration_in': 30}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(len(response.json()['manufacturers']), 1)

    def test_patch_clearing_all_filters(self):
        alert = make_alert(manufacturers=[make_manufacturer()])
        response = self.client.patch(api_url('alert-detail', alert.pk), {'manufacturers': []}, format='json')
        self.assertEqual(response.status_code, 400)


class ExcludeRuleAPITestCase(APITestCase):
    def test_create(self):
        contact = make_contact()
        device = make_device('lab-fw1')
        response = self.post(
            'excluderule',
            {
                'name': 'Ignore Lab',
                'reason': 'Devices in lab are using temporary licenses',
                'requestor': contact.pk,
                'devices': [device.pk],
            },
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()['requestor']['id'], contact.pk)

    def test_required_fields(self):
        response = self.post('excluderule', {'name': 'Ignore Lab', 'manufacturers': [make_manufacturer().pk]})
        self.assertEqual(response.status_code, 400)
        self.assertIn('reason', response.json())
        self.assertIn('requestor', response.json())
