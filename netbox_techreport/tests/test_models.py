from django.core.exceptions import ValidationError
from django.test import TestCase

from netbox_techreport.models import SECRET_MASK, Alert, EmailServer, ExcludeRule

from .helpers import make_contact, make_email_server, make_manufacturer, validated


class EmailServerTestCase(TestCase):
    def test_defaults(self):
        server = make_email_server()
        self.assertEqual(server.port, 25)
        self.assertEqual(server.security, 'none')
        self.assertFalse(server.has_credentials)

    def test_password_required_with_username(self):
        with self.assertRaises(ValidationError) as cm:
            make_email_server(username='MailSenderAccount')
        self.assertIn('password', cm.exception.message_dict)
        server = make_email_server(username='MailSenderAccount', password='MailSenderPassword')
        self.assertTrue(server.has_credentials)

    def test_port_range(self):
        for port in (0, 65536):
            with self.assertRaises(ValidationError) as cm:
                make_email_server(f'Mail {port}', port=port)
            self.assertIn('port', cm.exception.message_dict)

    def test_invalid_sender(self):
        with self.assertRaises(ValidationError) as cm:
            make_email_server(email_from='not-an-email')
        self.assertIn('email_from', cm.exception.message_dict)

    def test_secrets_masked_in_snapshot(self):
        """The changelog / event snapshots never carry the credentials."""
        server = make_email_server(username='MailSenderAccount', password='MailSenderPassword')
        data = server.serialize_object()
        self.assertEqual(data['username'], SECRET_MASK)
        self.assertEqual(data['password'], SECRET_MASK)
        self.assertEqual(make_email_server('Open relay').serialize_object()['password'], '')


class AlertTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.mail = make_email_server()

    def alert(self, **kwargs):
        kwargs.setdefault('alert_to', 'person1@example.com')
        return Alert(name='FW Alerting', email_settings=self.mail, **kwargs)

    def test_defaults(self):
        alert = validated(self.alert(), manufacturers=[make_manufacturer()])
        self.assertEqual(alert.expiration_in, 25)
        self.assertTrue(alert.repeat_warning)
        self.assertEqual(alert.report_type, 'eol')

    def test_at_least_one_filter(self):
        with self.assertRaises(ValidationError) as cm:
            validated(self.alert())
        self.assertIn('At least one of the filters', str(cm.exception))
        with self.assertRaises(ValidationError):
            validated(self.alert(), manufacturers=[], devices=[])

    def test_filters_not_revalidated_without_changes(self):
        """Bulk edit saves without the filters: they are kept and not re-checked."""
        alert = validated(self.alert(), manufacturers=[make_manufacturer()])
        alert = Alert.objects.get(pk=alert.pk)
        alert.expiration_in = 30
        alert.full_clean()

    def test_alert_to(self):
        alert = validated(
            self.alert(alert_to=' person1@example.com , person2@example.com'), manufacturers=[make_manufacturer()]
        )
        self.assertEqual(alert.alert_to, 'person1@example.com,person2@example.com')
        self.assertEqual(alert.recipients, ['person1@example.com', 'person2@example.com'])
        for value in ('person1@example.com;person2@example.com', 'person1@example.com,', 'nobody'):
            with self.assertRaises(ValidationError) as cm:
                validated(self.alert(alert_to=value), manufacturers=[make_manufacturer()])
            self.assertIn('alert_to', cm.exception.message_dict)


class ExcludeRuleTestCase(TestCase):
    def test_required_fields(self):
        with self.assertRaises(ValidationError) as cm:
            validated(ExcludeRule(name='Ignore Lab'), manufacturers=[make_manufacturer()])
        self.assertIn('reason', cm.exception.message_dict)
        self.assertIn('requestor', cm.exception.message_dict)

    def test_at_least_one_filter(self):
        rule = ExcludeRule(name='Ignore Lab', reason='Lab', requestor=make_contact())
        with self.assertRaises(ValidationError):
            validated(rule)
        validated(rule, manufacturers=[make_manufacturer()])

    def test_email_server_protected(self):
        from django.db.models import ProtectedError

        from .helpers import make_alert

        alert = make_alert(manufacturers=[make_manufacturer()])
        with self.assertRaises(ProtectedError):
            EmailServer.objects.get(pk=alert.email_settings_id).delete()
