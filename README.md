# netbox-tech-report-plugin (Tech Reports)

This NetBox plugin lets you view reports and set up alerts based on rules you define.

The first version has one report, **Expirations**. It lists every Device, Module and Virtual Machine with its
**EoL** date ("End of Support") or support **Contract** end date, both taken from
[netbox-lifecycle](https://github.com/DanSheps/netbox-lifecycle). **Alerts** send a webhook to the Report Agent,
which e-mails the recipients once an item's date is close (see [architecture.md](architecture.md)).

## Compatibility

| Plugin Version | NetBox Version | netbox-lifecycle | Python Version |
| --- | --- | --- | --- |
| 1.0.0 | 4.6.x | 1.1.9 (optional) | \>= 3.12 |

The pinned combination built and deployed by this repo's CI/CD pipeline is tracked in [`versions.sh`](versions.sh)
and [`plugin_requirements.txt`](ci/docker/plugin_requirements.txt).

## Data model

The plugin menu **Tech Reports** has three sections.

### Reports

**Expirations** (`/plugins/techreport/expirations/`) is read-only. It has a menu to pick the report (**EoL** or
**Contract**), five summary counters, and a table of every item sorted by criticality. Clicking a counter narrows the
table to that bucket. The table can also be exported as CSV.

| Bucket | Days to the date | Color |
| --- | --- | --- |
| Expired | the date has passed | dark red |
| Expiration in 10 days | 10 – 0 | red |
| Expiration in 30 days | 30 – 11 | yellow |
| Expiration in 60 days | 60 – 31 | gray |
| No Expiration Soon | more than 60, or no valid date | green |

Where the dates come from:

- **EoL** is the End of Support of the Hardware Lifecycle assigned to the item's Device Type or Module Type. Virtual
  Machines have no hardware lifecycle, so they never have an EoL date.
- **Contract** is the end of the item's Support Contract Assignments: the assignment's own end date if it has one,
  otherwise the contract's. If an item has several contracts, the latest end date counts. Assignments for a license
  are ignored. An assignment that names a module belongs to that module, not to its device.

Items in status **Decommissioning** never appear, and neither do items covered by an **Exclude Rule**; the page says
so in a note at the top. If netbox-lifecycle is not installed, the report is empty.

### Rules

An **Alert** (`/plugins/techreport/alerts/`) has these fields:

- Name
- Report Type (EoL or Contract)
- Days to Expiration (default 25)
- Re-Send alert every day (default on)
- Email Settings (one Email Server)
- Email Address/es (comma-separated)
- Filters (see below)
- Optional JSON, description, comments and tags

An alert fires for every item it covers whose date is at most *Days to Expiration* away, or has already passed.

- With **Re-Send** on, it repeats every day until the item no longer matches. That happens when the item is set to
  Decommissioning, its date moves beyond Days to Expiration, the rule no longer covers it, or an exclude rule covers
  it.
- With **Re-Send** off, the alert is sent once per item. The same events reset it, so it is sent again if the item
  matches later.

### Settings

- An **Email Server** (`/plugins/techreport/emails/`) has a sender address, server address, port (default 25),
  connection security (None, STARTTLS or TLS) and an optional username and password. The password is required when a
  username is set.
- An **Exclude Rule** (`/plugins/techreport/exclude/`) has a name, a reason, a requestor (Contact) and filters. Every
  item it covers is removed from the reports **and from alerting**.

### Filters (Alerts and Exclude Rules)

There are six filters: Manufacturers, Platforms, Device Types, Devices, Modules and Virtual Machines.

- At least one filter must be set.
- All filters that are set must match (AND). Within one filter, any of its values matches (OR).
- Any combination is allowed. A combination that matches nothing (e.g. Juniper + FortiOS) simply has no effect.

Each filter applies to each object type as follows:

| Filter | Device | Module | Virtual Machine |
| --- | --- | --- | --- |
| Manufacturers | its device type's | its module type's | its platform's |
| Platforms | its platform | its device's platform | its platform |
| Device Types | its device type | its device's device type | never matches |
| Devices | the device | modules installed in it | never matches |
| Modules | never matches | the module | never matches |
| Virtual Machines | never matches | never matches | the VM |

### Email Server credentials

The username and password are secrets:

- The edit form never sends them to the browser. Leaving a field empty keeps the stored value, and
  *Remove username and password* clears both.
- Detail pages show `********` instead of the values.
- The changelog stores only `********`.
- The REST API accepts them as write-only fields. It returns them only to users who hold the custom action
  **`reveal`** on Email Servers (Admin › Permissions › *Additional actions*), and superusers always do. Give that
  action to the Report Agent's API token, so it can read the SMTP settings.

The values are stored unencrypted in the NetBox database.

## Alerts and webhooks (Report Agent)

See [architecture.md](architecture.md) for the sequence diagram.

1. **Rule setup.** In NetBox, create a Webhook pointing to the Report Agent. Then create an Event Rule for the object
   types *Alert* and *Email Server*, on the events *Object created / updated / deleted*, that triggers this webhook.
   On every change the agent resyncs its rules with `GET /api/plugins/techreport/alerts/` (plus `/emails/`).
2. **Event triggered.** Create a second Event Rule for the object type *Alert*, on the event **Tech Reports alert
   triggered**, with the same webhook.
   - A NetBox system job runs every day at **00:01** in NetBox's `TIME_ZONE`. The rqworker schedules it, and its
     runs are listed under *Operations › Jobs*.
   - The job evaluates every alert, and each alert that matches fires the event once, with all its items. Each firing
     is also recorded in the alert's journal.
   - The payload holds every field of the alert (`id` first, so the agent can match its cached rule) plus
     `report_date` and `items`.

Each entry in `items` looks like this:

```json
{"type": "device", "id": 7, "name": "hq-fw-1", "url": "https://netbox.example.com/dcim/devices/7/",
 "status": "active", "parent_device": null, "manufacturer": {"id": 2, "name": "Fortinet"},
 "model": {"id": 3, "name": "FortiGate 100F"}, "platform": {"id": 2, "name": "FortiOS"},
 "date": "2026-12-17", "days_left": 8, "state": "in-10-days"}
```

Set `PLUGINS_CONFIG = {'netbox_techreport': {'netbox_url': 'https://netbox.example.com'}}` so the `url` links are
absolute.

## Installation

### Option A: existing NetBox installation

```bash
source /opt/netbox/venv/bin/activate
pip install netbox-lifecycle==1.1.9   # source of the EoL / contract dates
pip install git+https://github.com/ThaseG/netbox-tech-report-plugin.git
```

Enable both in `configuration.py` (or `plugins.py`):

```python
PLUGINS = ["netbox_lifecycle", "netbox_techreport"]
PLUGINS_CONFIG = {"netbox_techreport": {"netbox_url": "https://netbox.example.com"}}
```

Then run `python manage.py migrate` and `python manage.py collectstatic --no-input`, and restart NetBox and its
rqworker. The rqworker runs the nightly alert job.

### Option B: Docker (bundled demo/CI stack)

[`ci/docker/`](ci/docker/) builds NetBox with this plugin and netbox-lifecycle baked in (pinned in
[`plugin_requirements.txt`](ci/docker/plugin_requirements.txt)). NetBox is served over plain HTTP on host port
`8084` (override with `NETBOX_HOST_PORT`), so it can run next to the sibling plugins' stacks on the same runner:
certificate plugin 8081, CVE plugin 8082, VPNaaS plugin 8083.

```bash
source versions.sh
cp ci/docker/.env.example ci/docker/.env   # fill in real values, see comments in the file
docker compose --env-file ci/docker/.env -f ci/docker/docker-compose.yml up -d --build
```

## Development

| Path | Purpose |
| --- | --- |
| [`netbox_techreport/`](netbox_techreport/) | The plugin: models, report engine (`expirations.py`), nightly alerts (`alerts.py`, `jobs.py`, `events.py`), REST API, UI views, migrations, tests. |
| [`ci/docker/`](ci/docker/) | Docker Compose stack + Dockerfile used both for local runs and the CI/CD deploy. |
| [`ci/scripts/`](ci/scripts/) | Pre-cleanup, live smoke test, demo data seeding. |
| [`versions.sh`](versions.sh) | Pinned NetBox version and the plugin's own release version. |

Run the test suite and linters the same way CI does:

```bash
ruff check netbox_techreport/
ruff format --check netbox_techreport/
python manage.py makemigrations netbox_techreport --check --dry-run
python manage.py test netbox_techreport
```

### CI/CD

[`.github/workflows/ci-cd.yml`](.github/workflows/ci-cd.yml) runs on every push to `main`, in the same seven stages
as netbox-vpnaas-plugin, netbox-cve-plugin and netbox-certificate-plugin:

1. **Pre-Clean** tears down this repo's previous stack *and wipes its volumes*, so every deploy starts from an empty
   database.
2. **Code-Review** runs `ruff`, `shellcheck`, `yamllint`, JSON validation of the seed data, and a check that
   `pyproject.toml`'s version matches `versions.sh`.
3. **Build** builds the NetBox + netbox-lifecycle + plugin image.
4. **CVE Scan** runs a Trivy scan of the image (report-only).
5. **Test** deploys the stack, then runs:
   - `manage.py check`
   - a migration drift check (`makemigrations netbox_techreport --check`)
   - the Django test suite (`manage.py test netbox_techreport`)
   - a live HTTP smoke test ([`ci/scripts/smoke-test.sh`](ci/scripts/smoke-test.sh)): session login, the plugin pages
     and netbox-lifecycle's list, and an API round trip on an Email Server (credentials rules), an Alert
     ("at least one filter", protected Email Server) and an Exclude Rule.
6. **Test Deployment** seeds demo data through the REST API
   ([`test-deployment.py`](ci/scripts/test-deployment.py) + [`test-deployment.json`](ci/scripts/test-deployment.json)).
   - The data: devices, modules and VMs of three manufacturers, a Decommissioning device, an excluded lab device,
     netbox-lifecycle EoL dates and support contracts, Email Servers, Alerts and an Exclude Rule.
   - Every bucket of both reports gets items. The script then checks that each seeded item is in the right bucket
     and the hidden ones are absent, and opens every plugin page.
7. **Deploy** tags the repo `v<NETBOX_TECHREPORT_PLUGIN_VERSION>` if that tag doesn't exist yet.

The pipeline needs the same repository Secrets and Variables as the sibling plugins (a self-hosted runner labelled
`netbox`). See [`ci/docker/.env.example`](ci/docker/.env.example) for the list and how to generate each value.

Because every deploy wipes the database, schema changes are edited directly into
[`0001_initial.py`](netbox_techreport/migrations/0001_initial.py) until the first real release.

## License

[BSD 3-Clause](LICENSE)
