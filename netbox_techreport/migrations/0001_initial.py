# Hand-maintained initial migration. Every CI deploy starts NetBox from an empty database
# (ci/scripts/pre-cleanup.sh), so until the first real release schema changes are edited in place
# here (regenerate with `makemigrations netbox_techreport` after deleting this file) instead of accumulating
# incremental migrations. CI's `makemigrations netbox_techreport --check` fails the build if this file and
# the models ever drift apart.

import django.core.validators
import django.db.models.deletion
import netbox.models.deletion
import taggit.managers
import utilities.json
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('dcim', '0241_nullify_empty_cable_end'),
        ('extras', '0140_imageattachment_image_size'),
        ('tenancy', '0024_default_ordering_indexes'),
        ('virtualization', '0057_alter_cluster__region_alter_cluster__site_group'),
    ]

    operations = [
        migrations.CreateModel(
            name='EmailServer',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False)),
                ('created', models.DateTimeField(auto_now_add=True, null=True)),
                ('last_updated', models.DateTimeField(auto_now=True, null=True)),
                ('custom_field_data', models.JSONField(blank=True, default=dict, encoder=utilities.json.CustomFieldJSONEncoder)),
                ('name', models.CharField(max_length=100, unique=True)),
                ('optional', models.JSONField(blank=True, null=True)),
                ('description', models.CharField(blank=True, max_length=200)),
                ('comments', models.TextField(blank=True)),
                ('email_from', models.EmailField(max_length=254)),
                ('server', models.CharField(max_length=255)),
                ('port', models.PositiveIntegerField(default=25, validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(65535)])),
                ('security', models.CharField(default='none', max_length=10)),
                ('username', models.CharField(blank=True, max_length=255)),
                ('password', models.CharField(blank=True, max_length=255)),
                ('tags', taggit.managers.TaggableManager(through='extras.TaggedItem', to='extras.Tag')),
            ],
            options={
                'verbose_name': 'Email Server',
                'verbose_name_plural': 'Email Servers',
                'ordering': ('name',),
                'abstract': False,
            },
            bases=(netbox.models.deletion.DeleteMixin, models.Model),
        ),
        migrations.CreateModel(
            name='Alert',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False)),
                ('created', models.DateTimeField(auto_now_add=True, null=True)),
                ('last_updated', models.DateTimeField(auto_now=True, null=True)),
                ('custom_field_data', models.JSONField(blank=True, default=dict, encoder=utilities.json.CustomFieldJSONEncoder)),
                ('name', models.CharField(max_length=100, unique=True)),
                ('optional', models.JSONField(blank=True, null=True)),
                ('description', models.CharField(blank=True, max_length=200)),
                ('comments', models.TextField(blank=True)),
                ('expiration_in', models.PositiveIntegerField(default=25, validators=[django.core.validators.MaxValueValidator(3650)])),
                ('repeat_warning', models.BooleanField(default=True)),
                ('alert_to', models.CharField(max_length=1000)),
                ('report_type', models.CharField(default='eol', max_length=20)),
                ('device_types', models.ManyToManyField(blank=True, related_name='+', to='dcim.devicetype')),
                ('devices', models.ManyToManyField(blank=True, related_name='+', to='dcim.device')),
                ('manufacturers', models.ManyToManyField(blank=True, related_name='+', to='dcim.manufacturer')),
                ('modules', models.ManyToManyField(blank=True, related_name='+', to='dcim.module')),
                ('platforms', models.ManyToManyField(blank=True, related_name='+', to='dcim.platform')),
                ('tags', taggit.managers.TaggableManager(through='extras.TaggedItem', to='extras.Tag')),
                ('virtual_machines', models.ManyToManyField(blank=True, related_name='+', to='virtualization.virtualmachine')),
                ('email_settings', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='alerts', to='netbox_techreport.emailserver')),
            ],
            options={
                'verbose_name': 'Alert',
                'verbose_name_plural': 'Alerts',
                'ordering': ('name',),
                'abstract': False,
            },
            bases=(netbox.models.deletion.DeleteMixin, models.Model),
        ),
        migrations.CreateModel(
            name='ExcludeRule',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False)),
                ('created', models.DateTimeField(auto_now_add=True, null=True)),
                ('last_updated', models.DateTimeField(auto_now=True, null=True)),
                ('custom_field_data', models.JSONField(blank=True, default=dict, encoder=utilities.json.CustomFieldJSONEncoder)),
                ('name', models.CharField(max_length=100, unique=True)),
                ('optional', models.JSONField(blank=True, null=True)),
                ('description', models.CharField(blank=True, max_length=200)),
                ('comments', models.TextField(blank=True)),
                ('reason', models.CharField(max_length=255)),
                ('device_types', models.ManyToManyField(blank=True, related_name='+', to='dcim.devicetype')),
                ('devices', models.ManyToManyField(blank=True, related_name='+', to='dcim.device')),
                ('manufacturers', models.ManyToManyField(blank=True, related_name='+', to='dcim.manufacturer')),
                ('modules', models.ManyToManyField(blank=True, related_name='+', to='dcim.module')),
                ('platforms', models.ManyToManyField(blank=True, related_name='+', to='dcim.platform')),
                ('requestor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='tenancy.contact')),
                ('tags', taggit.managers.TaggableManager(through='extras.TaggedItem', to='extras.Tag')),
                ('virtual_machines', models.ManyToManyField(blank=True, related_name='+', to='virtualization.virtualmachine')),
            ],
            options={
                'verbose_name': 'Exclude Rule',
                'verbose_name_plural': 'Exclude Rules',
                'ordering': ('name',),
                'abstract': False,
            },
            bases=(netbox.models.deletion.DeleteMixin, models.Model),
        ),
        migrations.CreateModel(
            name='AlertDelivery',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False)),
                ('item_type', models.CharField(max_length=20)),
                ('object_id', models.PositiveBigIntegerField()),
                ('sent', models.DateField()),
                ('alert', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='deliveries', to='netbox_techreport.alert')),
            ],
            options={
                'verbose_name': 'Alert Delivery',
                'verbose_name_plural': 'Alert Deliveries',
                'ordering': ('alert', 'item_type', 'object_id'),
                'constraints': [models.UniqueConstraint(fields=('alert', 'item_type', 'object_id'), name='netbox_techreport_alertdelivery_unique_item')],
            },
        ),
    ]
