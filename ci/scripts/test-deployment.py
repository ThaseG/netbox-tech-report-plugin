#!/usr/bin/env python3
"""Seeds the freshly-deployed NetBox instance with representative demo data
(devices, modules and virtual machines of a few manufacturers, a decommissioning
device, netbox-lifecycle EoL dates and support contracts, and one of every
netbox_techreport object type: e-mail servers, alerts, an exclude rule) via the
REST API, so there's something real to look at when showcasing/testing the
plugin manually — every bucket of the Expirations report has items in it.

Every CI deploy wipes the database (ci/scripts/pre-cleanup.sh), so this
always runs against an empty instance — no need to worry about existing
data or idempotency. Run after smoke-test.sh, against the same live
instance (NETBOX_URL, default http://localhost:8084) and superuser token.

All the actual data lives in test-deployment.json, next to this script, as
an ordered mapping of {api_endpoint_path: [payload, ...]}. This script is a
generic engine, not per-object-type logic: it POSTs every payload to its
endpoint, in file order, resolving any field listed in REFERENCE_FIELDS
below from a slug/name/model string into the real id of an object created
earlier in the same run.

File order in the JSON *is* creation order — an object referenced by a
later entry must be listed earlier in the file: device / module types before
the devices, modules and hardware lifecycles using them, contracts before their
assignments, e-mail servers before the alerts sending through them. JSON can't hold comments, so
that ordering requirement — and the object graph itself — is documented here
and in REFERENCE_FIELDS instead.

Special values and keys:
- "@today", "@today+N", "@today-N" -> that ISO date relative to the day the
  script runs; "@now-Nd" -> that ISO datetime (UTC), N days ago.
- "_patch": {...} on a payload is sent as a PATCH right after the object is
  created (e.g. to exercise an update through the API).

After seeding, the Expirations report is checked against the seeded dates
(check_report: decommissioning and excluded devices absent, every item in the
bucket its date puts it in), then every plugin web page is opened with a real
session login (browse_all): each list (default columns, plus both CSV exports,
which go through every column), both reports with every bucket and their CSV
export, and the detail / edit / delete / changelog / journal pages of every
seeded object. The Django test suite
renders the same pages against its own fixtures; this catches what only
real data shows. Any non-200 fails the job and prints NetBox's error.

Stdlib-only (urllib), matching smoke-test.sh's dependency-free approach —
no extra `pip install` needed on the runner.
"""

import html
import http.cookiejar
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

BASE_URL = None
API_AUTH_HEADER = None

DATA_FILE = Path(__file__).with_name('test-deployment.json')

# For each endpoint, which fields hold references to other objects rather
# than literal values, and which endpoint those references resolve
# against. A referenced object is looked up by the identity key it was
# created with (see identity()) — deliberately explicit per field/endpoint
# rather than inferred from the value itself, so a typo'd or wrong-endpoint
# reference fails loudly instead of silently resolving against the wrong
# thing. This table is also the object graph's documentation.
REFERENCE_FIELDS = {
    'dcim/platforms/': {
        'manufacturer': 'dcim/manufacturers/',
    },
    'dcim/device-types/': {
        'manufacturer': 'dcim/manufacturers/',
    },
    'dcim/module-types/': {
        'manufacturer': 'dcim/manufacturers/',
    },
    'dcim/devices/': {
        'site': 'dcim/sites/',
        'device_type': 'dcim/device-types/',
        'role': 'dcim/device-roles/',
        'platform': 'dcim/platforms/',
    },
    'dcim/module-bays/': {
        'device': 'dcim/devices/',
    },
    'dcim/modules/': {
        'device': 'dcim/devices/',
        'module_bay': 'dcim/module-bays/',
        'module_type': 'dcim/module-types/',
    },
    'virtualization/clusters/': {
        'type': 'virtualization/cluster-types/',
    },
    'virtualization/virtual-machines/': {
        'cluster': 'virtualization/clusters/',
        'platform': 'dcim/platforms/',
    },
    'plugins/lifecycle/hardwarelifecycle/': {
        'assigned_object_id': None,  # "<endpoint>::<key>" (device type or module type)
    },
    'plugins/lifecycle/supportcontract/': {
        'vendor': 'plugins/lifecycle/vendor/',
    },
    'plugins/lifecycle/supportcontractassignment/': {
        'contract': 'plugins/lifecycle/supportcontract/',
        'device': 'dcim/devices/',
        'module': 'dcim/modules/',
        'virtual_machine': 'virtualization/virtual-machines/',
    },
    'plugins/techreport/alerts/': {
        'email_settings': 'plugins/techreport/emails/',
        'manufacturers': 'dcim/manufacturers/',
        'platforms': 'dcim/platforms/',
        'device_types': 'dcim/device-types/',
        'devices': 'dcim/devices/',
        'modules': 'dcim/modules/',
        'virtual_machines': 'virtualization/virtual-machines/',
    },
    'plugins/techreport/exclude/': {
        'requestor': 'tenancy/contacts/',
        'manufacturers': 'dcim/manufacturers/',
        'platforms': 'dcim/platforms/',
        'device_types': 'dcim/device-types/',
        'devices': 'dcim/devices/',
        'modules': 'dcim/modules/',
        'virtual_machines': 'virtualization/virtual-machines/',
    },
}

# Identity key of each created object, in order of preference (modules and support contracts have no name;
# hardware lifecycles have none at all and are never referenced).
IDENTITY_FIELDS = ('slug', 'name', 'model', 'contract_id', 'serial')

RELATIVE_DATE = re.compile(r'^@today(?:([+-])(\d+))?$')
RELATIVE_DATETIME = re.compile(r'^@now(?:-(\d+)d)?$')


def env(name):
    value = os.environ.get(name)
    if not value:
        fail(f'{name} must be set')
    return value


def fail(message):
    print(f'TEST DEPLOYMENT FAILED: {message}', file=sys.stderr)
    sys.exit(1)


def api(method, path, payload=None):
    url = f'{BASE_URL}/api/{path}'
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            'Authorization': API_AUTH_HEADER,
            'Content-Type': 'application/json',
            'Accept': 'application/json',
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read()
            return json.loads(body) if body else None
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors='replace')
        fail(f'{method} {path} -> HTTP {e.code}\n{body}')
    except urllib.error.URLError as e:
        fail(f'{method} {path} -> {e}')


def identity(endpoint, payload):
    return next((payload[key] for key in IDENTITY_FIELDS if payload.get(key) is not None), None)


def resolve(value, target_endpoint, created_objects):
    """Look up a single identity-key reference against objects already
    created (earlier in the JSON file) at target_endpoint. A value of the form
    "<endpoint>::<key>" names its endpoint itself — for fields that can point
    at more than one object type (a hardware lifecycle's device type / module type)."""
    if isinstance(value, str) and '::' in value:
        target_endpoint, value = value.split('::', 1)
    cache = created_objects.get(target_endpoint, {})
    if value not in cache:
        fail(
            f'Cannot resolve reference {value!r} against {target_endpoint} — no object with that identity has '
            f'been created yet. Check test-deployment.json lists it earlier, and that the value is spelled '
            f'exactly right.'
        )
    return cache[value]


def resolve_field(value, target_endpoint, created_objects):
    """A reference field's value is either a single key (FK) or a list of
    them (M2M) — resolve whichever shape it is."""
    if isinstance(value, list):
        return [resolve(v, target_endpoint, created_objects) for v in value]
    return resolve(value, target_endpoint, created_objects)


def resolve_relative(value):
    """'@today[+-N]' -> ISO date, '@now[-Nd]' -> ISO datetime (UTC); anything else unchanged."""
    if not isinstance(value, str):
        return value
    match = RELATIVE_DATE.match(value)
    if match:
        sign, days = match.groups()
        offset = int(days or 0) * (-1 if sign == '-' else 1)
        return (date.today() + timedelta(days=offset)).isoformat()
    match = RELATIVE_DATETIME.match(value)
    if match:
        moment = datetime.now(timezone.utc) - timedelta(days=int(match.group(1) or 0))
        return moment.replace(microsecond=0).isoformat().replace('+00:00', 'Z')
    return value


def prepare(payload, reference_fields, created_objects):
    resolved = {field: resolve_relative(value) for field, value in payload.items()}
    for field, target_endpoint in reference_fields.items():
        if field in resolved and resolved[field] is not None:
            resolved[field] = resolve_field(resolved[field], target_endpoint, created_objects)
    return resolved


def create_all(data):
    """Create everything in data; returns the web URLs (display_url) of the plugin's objects."""
    created_objects = {}  # endpoint -> {identity key: id}
    plugin_pages = []
    for endpoint, payloads in data.items():
        print(f'Creating {len(payloads)} object(s) at {endpoint}...')
        reference_fields = REFERENCE_FIELDS.get(endpoint, {})
        cache = created_objects.setdefault(endpoint, {})
        for payload in payloads:
            payload = dict(payload)
            patch = payload.pop('_patch', None)
            obj = api('POST', endpoint, prepare(payload, reference_fields, created_objects))
            print(f'  created {endpoint}: {obj["display"]} (id={obj["id"]})')
            if patch:
                obj = api('PATCH', f'{endpoint}{obj["id"]}/', prepare(patch, reference_fields, created_objects))
                print(f'    updated {endpoint}: {obj["display"]} -> {", ".join(sorted(patch))}')
            if endpoint.startswith('plugins/techreport/'):  # netbox-lifecycle's pages are its own to test
                plugin_pages.append(obj['display_url'])
            key = identity(endpoint, payload)
            if key is not None:
                if key in cache:
                    fail(f'Duplicate identity {key!r} for {endpoint} in {DATA_FILE.name}')
                cache[key] = obj['id']
    return plugin_pages


#
# Web pages (session login, like a person in a browser)
#

PLUGIN_LISTS = (
    '/plugins/techreport/alerts/',
    '/plugins/techreport/emails/',
    '/plugins/techreport/exclude/',
)
REPORT_URL = '/plugins/techreport/expirations/'
REPORT_TYPES = ('eol', 'contract')
REPORT_STATES = ('', 'expired', 'in-10-days', 'in-30-days', 'in-60-days', 'not-soon')
OBJECT_SUBPAGES = ('', 'edit/', 'delete/', 'changelog/', 'journal/')


def web_session(password):
    """An opener logged in as admin through /login/ (CSRF cookie + form POST)."""
    cookies = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookies))
    login_url = f'{BASE_URL}/login/'
    opener.open(login_url, timeout=30).read()
    csrf = next((cookie.value for cookie in cookies if cookie.name == 'csrftoken'), None)
    if not csrf:
        fail('could not get a CSRF token from /login/')
    form = urllib.parse.urlencode({'csrfmiddlewaretoken': csrf, 'username': 'admin', 'password': password})
    request = urllib.request.Request(
        login_url, data=form.encode(), headers={'Referer': login_url, 'X-CSRFToken': csrf}, method='POST'
    )
    with opener.open(request, timeout=30) as response:
        # A failed login re-renders the form (200 on /login/); a good one redirects away from it.
        if urllib.parse.urlparse(response.url).path.startswith('/login/'):
            fail('web login as admin failed (check NETBOX_SUPERUSER_PASSWORD)')
    return opener


def error_summary(body):
    """The exception from NetBox's 500 page (templates/500.html: <pre><strong>{{ exception }}</strong><br />
    {{ error }}...), e.g. "<class 'KeyError'> 'Critical'"; otherwise the start of the page's text."""
    match = re.search(r'<pre[^>]*><strong>(.*?)</strong><br\s*/?>\s*(.*?)\n', body, re.S)
    if match:
        return ' '.join(html.unescape(part).strip() for part in match.groups())[:500]
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', body))).strip()[:500]


def browse(opener, url):
    full_url = url if url.startswith('http') else f'{BASE_URL}{url}'
    try:
        with opener.open(full_url, timeout=60) as response:
            response.read()
            return None
    except urllib.error.HTTPError as e:
        return f'GET {full_url} -> HTTP {e.code}\n{error_summary(e.read().decode(errors="replace"))}'
    except urllib.error.URLError as e:
        return f'GET {full_url} -> {e}'


# What the Expirations report must show for the seeded data (test-deployment.json): {object: bucket}. Not listed:
# old-rtr-1 (Decommissioning) and lab-fw-1 (exclude rule "Ignore Lab") must not appear at all.
EXPECTED_REPORTS = {
    'eol': {
        'hq-rtr-1': 'Expired',
        'hq-fw-1': 'Expiration in 10 days',
        'hq-fw-2': 'Expiration in 10 days',
        'hq-rtr-2': 'Expiration in 30 days',
        'hq-sw-1': 'Expiration in 60 days',
        'hq-fw-vm-1': 'No Expiration Soon',
        'hq-app-vm-1': 'No Expiration Soon',
    },
    'contract': {
        'hq-sw-1': 'Expired',
        'hq-rtr-1': 'Expiration in 10 days',
        'hq-fw-2': 'Expiration in 30 days',
        'hq-fw-1': 'Expiration in 60 days',
        'hq-fw-vm-1': 'Expiration in 60 days',
        'hq-rtr-2': 'No Expiration Soon',
        'hq-app-vm-1': 'No Expiration Soon',
    },
}
HIDDEN = ('old-rtr-1', 'lab-fw-1')


def check_report(opener):
    """The CSV export of both reports holds every seeded item in the right bucket, and nothing hidden."""
    import csv
    import io

    for report_type, expected in EXPECTED_REPORTS.items():
        with opener.open(f'{BASE_URL}{REPORT_URL}?type={report_type}&export=csv', timeout=60) as response:
            rows = list(csv.DictReader(io.StringIO(response.read().decode())))
        found = {row['Object']: row['Expiration'] for row in rows if row['Type'] != 'Module'}
        for name in HIDDEN:
            if name in found:
                fail(f'{report_type} report lists {name}, which must be hidden')
        wrong = {name: (found.get(name), bucket) for name, bucket in expected.items() if found.get(name) != bucket}
        if wrong:
            fail(f'{report_type} report: unexpected buckets (got, expected): {wrong}')
        print(f'  {report_type} report: {len(rows)} item(s), every seeded item in its bucket')


def browse_all(object_pages, password):
    opener = web_session(password)
    check_report(opener)
    pages = []
    for list_url in PLUGIN_LISTS:
        pages += [list_url, f'{list_url}?export=table', f'{list_url}?export=']
    for report_type in REPORT_TYPES:
        pages += [f'{REPORT_URL}?type={report_type}&state={state}' for state in REPORT_STATES]
        pages.append(f'{REPORT_URL}?type={report_type}&export=csv')
    pages += [f'{url}{subpage}' for url in object_pages for subpage in OBJECT_SUBPAGES]

    print(f'Opening {len(pages)} web page(s)...')
    errors = [error for error in (browse(opener, page) for page in pages) if error]
    if errors:
        fail(f'{len(errors)} of {len(pages)} web page(s) failed:\n\n' + '\n\n'.join(errors))
    print(f'  all {len(pages)} pages returned 200')


def main():
    global BASE_URL, API_AUTH_HEADER
    BASE_URL = os.environ.get('NETBOX_URL', 'http://localhost:8084').rstrip('/')
    # Same v2-token bearer scheme as smoke-test.sh: Bearer nbt_<key>.<secret>
    API_AUTH_HEADER = f'Bearer nbt_{env("NETBOX_SUPERUSER_API_KEY")}.{env("NETBOX_SUPERUSER_API_TOKEN")}'

    with DATA_FILE.open() as f:
        data = json.load(f)

    object_pages = create_all(data)
    print('Test deployment data created successfully.')

    browse_all(object_pages, env('NETBOX_SUPERUSER_PASSWORD'))
    print('All web pages render with the demo data.')


if __name__ == '__main__':
    main()
