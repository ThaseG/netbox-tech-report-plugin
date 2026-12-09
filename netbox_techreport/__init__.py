from netbox.plugins import PluginConfig


class NetBoxTechReportConfig(PluginConfig):
    name = 'netbox_techreport'
    verbose_name = 'Tech Reports'
    description = 'Expiration reports (EoL / support contracts) with e-mail alert rules and exclude rules.'
    version = '0.1.0'
    author = 'ThaseG'
    author_email = ''
    base_url = 'techreport'
    min_version = '4.6.0'
    max_version = '4.99'
    default_settings = {
        # Base URL of this NetBox (e.g. https://netbox.example.com), used for the item links in the alert
        # webhook payload. Empty: the links are relative paths.
        'netbox_url': '',
    }

    def ready(self):
        super().ready()
        from . import jobs  # noqa: F401 — registers the nightly expiration alert job (system job)
        from .events import register_event_types

        register_event_types()


config = NetBoxTechReportConfig
