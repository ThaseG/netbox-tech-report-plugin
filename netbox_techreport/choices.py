from utilities.choices import ChoiceSet


class ReportTypeChoices(ChoiceSet):
    """The reports of the Expirations page (data-model.txt): which date of an item is checked."""

    EOL = 'eol'
    CONTRACT = 'contract'

    CHOICES = (
        (EOL, 'EoL', 'blue'),
        (CONTRACT, 'Contract', 'purple'),
    )


class ConnectionSecurityChoices(ChoiceSet):
    NONE = 'none'
    STARTTLS = 'starttls'
    TLS = 'tls'

    CHOICES = (
        (NONE, 'None', 'gray'),
        (STARTTLS, 'STARTTLS', 'blue'),
        (TLS, 'TLS', 'green'),
    )


class ExpirationStateChoices(ChoiceSet):
    """Summary buckets of the Expirations report, most critical first."""

    EXPIRED = 'expired'
    DAYS_10 = 'in-10-days'
    DAYS_30 = 'in-30-days'
    DAYS_60 = 'in-60-days'
    NOT_SOON = 'not-soon'

    CHOICES = (
        (EXPIRED, 'Expired'),
        (DAYS_10, 'Expiration in 10 days'),
        (DAYS_30, 'Expiration in 30 days'),
        (DAYS_60, 'Expiration in 60 days'),
        (NOT_SOON, 'No Expiration Soon'),
    )


# Colors from data-model.txt (dark red, red, yellow, gray, green): background + readable text color.
STATE_STYLES = {
    ExpirationStateChoices.EXPIRED: ('#8b0000', '#ffffff'),
    ExpirationStateChoices.DAYS_10: ('#d63939', '#ffffff'),
    ExpirationStateChoices.DAYS_30: ('#f59f00', '#1d273b'),
    ExpirationStateChoices.DAYS_60: ('#868e96', '#ffffff'),
    ExpirationStateChoices.NOT_SOON: ('#2fb344', '#ffffff'),
}


class ItemTypeChoices(ChoiceSet):
    """The NetBox objects a report lists (and a rule's filters select)."""

    DEVICE = 'device'
    MODULE = 'module'
    VIRTUAL_MACHINE = 'virtual-machine'

    CHOICES = (
        (DEVICE, 'Device'),
        (MODULE, 'Module'),
        (VIRTUAL_MACHINE, 'Virtual Machine'),
    )
