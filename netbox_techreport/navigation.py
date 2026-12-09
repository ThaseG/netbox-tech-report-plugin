from netbox.plugins import PluginMenu, PluginMenuButton, PluginMenuItem


def item(model_name, link_text):
    return PluginMenuItem(
        link=f'plugins:netbox_techreport:{model_name}_list',
        link_text=link_text,
        permissions=[f'netbox_techreport.view_{model_name}'],
        buttons=(
            PluginMenuButton(
                f'plugins:netbox_techreport:{model_name}_add',
                'Add',
                'mdi mdi-plus-thick',
                permissions=[f'netbox_techreport.add_{model_name}'],
            ),
        ),
    )


# Menu groups mirror the three sections of data-model.txt: Reports, Rules, Settings.
report_items = (
    PluginMenuItem(
        link='plugins:netbox_techreport:expirations',
        link_text='Expirations',
        permissions=['dcim.view_device'],
    ),
)
rule_items = (item('alert', 'Alerts'),)
settings_items = (
    item('emailserver', 'Email Servers'),
    item('excluderule', 'Exclude Rules'),
)

menu = PluginMenu(
    label='Tech Reports',
    groups=(
        ('Reports', report_items),
        ('Rules', rule_items),
        ('Settings', settings_items),
    ),
    icon_class='mdi mdi-file-chart',
)
