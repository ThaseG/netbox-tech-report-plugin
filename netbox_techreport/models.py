"""
Tech Reports data model (data-model.txt): Alerts (section "Rules"), Email Servers and Exclude Rules (section
"Settings"), plus AlertDelivery, the internal bookkeeping that lets an alert with "Re-Send alert every day"
disabled be sent only once per item.
"""

from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, validate_email
from django.db import models
from django.urls import reverse
from netbox.models import NetBoxModel

from .choices import ConnectionSecurityChoices, ItemTypeChoices, ReportTypeChoices

# The filter fields of Alerts and Exclude Rules ("One of following is mandatory" in data-model.txt).
SELECTOR_FIELDS = ('manufacturers', 'platforms', 'device_types', 'devices', 'modules', 'virtual_machines')

# Email Server fields hidden as secrets: masked in the UI and the changelog, write-only in the REST API
# unless the user holds REVEAL_PERMISSION (the Report Agent's API token needs it to send mail).
SECRET_FIELDS = ('username', 'password')
SECRET_MASK = '********'
REVEAL_PERMISSION = 'netbox_techreport.reveal_emailserver'

REPEAT_HINT = (
    'It repeats every day until the item no longer matches: 1. Device, module or virtual machine is set to '
    'Decommissioning or 2. EoL or Contract date moves beyond Days to Expiration or 3. Rule no longer covers the '
    'item or 4. Exclude rule covers the item. If disabled, the alert is sent once; the same events reset it, so it '
    'can be sent again if the item matches later.'
)


class TechReportModel(NetBoxModel):
    """
    Common fields of every Tech Reports object: a unique name plus optional JSON, description and comments.
    Tags, custom fields, journaling and change logging come from NetBoxModel.
    """

    name = models.CharField(max_length=100, unique=True)
    optional = models.JSONField(blank=True, null=True, verbose_name='Optional JSON parameters')
    description = models.CharField(max_length=200, blank=True)
    comments = models.TextField(blank=True)

    # URL name of the detail view, e.g. 'alert' -> plugins:netbox_techreport:alert
    url_name = None

    class Meta:
        abstract = True
        ordering = ('name',)

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse(f'plugins:netbox_techreport:{self.url_name}', args=[self.pk])


class SelectorModel(TechReportModel):
    """
    A rule selecting Devices, Modules and Virtual Machines (Alerts, Exclude Rules). At least one filter must be
    set; filters are combined with AND, the values of one filter with OR (see expirations.SELECTOR_LOOKUPS for how
    each filter applies to each object type).
    """

    manufacturers = models.ManyToManyField(
        to='dcim.Manufacturer', related_name='+', blank=True, verbose_name='Manufacturers'
    )
    platforms = models.ManyToManyField(to='dcim.Platform', related_name='+', blank=True, verbose_name='Platforms')
    device_types = models.ManyToManyField(
        to='dcim.DeviceType', related_name='+', blank=True, verbose_name='Device Types'
    )
    devices = models.ManyToManyField(to='dcim.Device', related_name='+', blank=True, verbose_name='Devices')
    modules = models.ManyToManyField(to='dcim.Module', related_name='+', blank=True, verbose_name='Modules')
    virtual_machines = models.ManyToManyField(
        to='virtualization.VirtualMachine', related_name='+', blank=True, verbose_name='Virtual Machines'
    )

    class Meta(TechReportModel.Meta):
        abstract = True

    def m2m_value(self, name):
        """
        The values of a many-to-many field as being saved. NetBox's API serializer passes them as
        `instance._m2m_values` before full_clean(); the edit forms do the same (forms.M2MValuesFormMixin).
        """
        pending = getattr(self, '_m2m_values', None) or {}
        if name in pending:
            return list(pending[name] or [])
        if not self.pk:
            return []
        return list(getattr(self, name).all())

    def clean_selectors(self, errors):
        pending = getattr(self, '_m2m_values', None) or {}
        if self.pk and not any(name in pending for name in SELECTOR_FIELDS):
            return  # filters not being changed (e.g. bulk edit)
        if not any(self.m2m_value(name) for name in SELECTOR_FIELDS):
            errors.setdefault(NON_FIELD_ERRORS, []).append(
                'At least one of the filters (Manufacturers, Platforms, Device Types, Devices, Modules, '
                'Virtual Machines) must be set.'
            )


class EmailServer(TechReportModel):
    email_from = models.EmailField(verbose_name='Email Sender')
    server = models.CharField(max_length=255, verbose_name='Email Server Address', help_text='Hostname or IP address')
    port = models.PositiveIntegerField(
        default=25,
        validators=[MinValueValidator(1), MaxValueValidator(65535)],
        verbose_name='Email Server Port',
    )
    security = models.CharField(
        max_length=10,
        choices=ConnectionSecurityChoices,
        default=ConnectionSecurityChoices.NONE,
        verbose_name='Connection Security',
        help_text='STARTTLS usually uses port 587, TLS usually uses port 465',
    )
    username = models.CharField(max_length=255, blank=True, verbose_name='Email Server Username')
    password = models.CharField(max_length=255, blank=True, verbose_name='Email Server Password')

    url_name = 'emailserver'
    clone_fields = ('email_from', 'server', 'port', 'security')

    class Meta(TechReportModel.Meta):
        verbose_name = 'Email Server'
        verbose_name_plural = 'Email Servers'

    def clean(self):
        super().clean()
        if self.username and not self.password:
            raise ValidationError({'password': 'Required when a username is set.'})

    @property
    def has_credentials(self):
        return bool(self.username)

    def serialize_object(self, exclude=None):
        """Changelog / event snapshots never contain the credentials, only whether they are set."""
        data = super().serialize_object(exclude=exclude)
        for name in SECRET_FIELDS:
            if name in data:
                data[name] = SECRET_MASK if data[name] else ''
        return data


class Alert(SelectorModel):
    expiration_in = models.PositiveIntegerField(
        default=25,
        validators=[MaxValueValidator(3650)],
        verbose_name='Days to Expiration',
        help_text='Alert once the EoL / Contract date is this many days away (or has passed)',
    )
    repeat_warning = models.BooleanField(
        default=True,
        verbose_name='Re-Send alert every day once Days to Expiration is reached',
        help_text=REPEAT_HINT,
    )
    email_settings = models.ForeignKey(
        to='netbox_techreport.EmailServer',
        on_delete=models.PROTECT,
        related_name='alerts',
        verbose_name='Email Settings',
    )
    alert_to = models.CharField(
        max_length=1000, verbose_name='Email Address/es', help_text='Separate emails with comma'
    )
    report_type = models.CharField(
        max_length=20,
        choices=ReportTypeChoices,
        default=ReportTypeChoices.EOL,
        verbose_name='Report Type',
    )

    url_name = 'alert'
    clone_fields = ('expiration_in', 'repeat_warning', 'email_settings', 'alert_to', 'report_type')

    class Meta(TechReportModel.Meta):
        verbose_name = 'Alert'
        verbose_name_plural = 'Alerts'

    def clean(self):
        super().clean()
        errors = {}
        if self.alert_to:
            invalid = [address for address in self.alert_to.split(',') if not valid_email(address.strip())]
            if invalid:
                errors['alert_to'] = [f'Not a valid email address: {", ".join(repr(a.strip()) for a in invalid)}.']
        self.clean_selectors(errors)
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        # Normalized here, not in clean(): the REST API validates a separate copy of the instance.
        self.alert_to = ','.join(self.recipients)
        super().save(*args, **kwargs)

    @property
    def recipients(self):
        return [address.strip() for address in self.alert_to.split(',') if address.strip()]


class ExcludeRule(SelectorModel):
    reason = models.CharField(max_length=255, verbose_name='Reason')
    requestor = models.ForeignKey(
        to='tenancy.Contact', on_delete=models.PROTECT, related_name='+', verbose_name='Requestor'
    )

    url_name = 'excluderule'
    clone_fields = ('requestor',)

    class Meta(TechReportModel.Meta):
        verbose_name = 'Exclude Rule'
        verbose_name_plural = 'Exclude Rules'

    def clean(self):
        super().clean()
        errors = {}
        self.clean_selectors(errors)
        if errors:
            raise ValidationError(errors)


class AlertDelivery(models.Model):
    """
    An item an alert has already been sent for. Only kept for alerts with "Re-Send alert every day" disabled;
    removed again as soon as the item no longer matches the alert, so it is sent again if it matches later.
    """

    alert = models.ForeignKey(to='netbox_techreport.Alert', on_delete=models.CASCADE, related_name='deliveries')
    item_type = models.CharField(max_length=20, choices=ItemTypeChoices)
    object_id = models.PositiveBigIntegerField()
    sent = models.DateField()

    class Meta:
        ordering = ('alert', 'item_type', 'object_id')
        constraints = (
            models.UniqueConstraint(
                fields=('alert', 'item_type', 'object_id'), name='netbox_techreport_alertdelivery_unique_item'
            ),
        )
        verbose_name = 'Alert Delivery'
        verbose_name_plural = 'Alert Deliveries'

    def __str__(self):
        return f'{self.alert}: {self.item_type} {self.object_id}'


def valid_email(address):
    try:
        validate_email(address)
    except ValidationError:
        return False
    return True
