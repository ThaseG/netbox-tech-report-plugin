import os

PLUGINS = [
    # Source of the EoL / support contract dates (ci/docker/plugin_requirements.txt).
    'netbox_lifecycle',
    'netbox_techreport',
]

PLUGINS_CONFIG = {
    'netbox_lifecycle': {},
    'netbox_techreport': {
        # Base URL used for the item links in the alert webhook payload (the Report Agent's e-mails).
        'netbox_url': f'https://{os.environ["NETBOX_DOMAIN"]}' if os.environ.get('NETBOX_DOMAIN') else '',
    },
}
