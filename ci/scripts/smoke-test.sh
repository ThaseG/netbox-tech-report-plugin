#!/usr/bin/env bash
# Live end-to-end smoke test against the actually-deployed instance over
# real HTTP — deliberately separate from netbox_techreport's Django test suite
# (`manage.py test netbox_techreport`, run earlier in the Test stage), which only
# exercises the app in-process and can't see problems in the real
# published-port -> WSGI path (container not listening, port not published,
# ALLOWED_HOSTS/CSRF misconfiguration, etc). This script is what would
# actually notice those. It targets the container's published port
# directly (NETBOX_URL, default http://localhost:8084), not the external
# reverse proxy in front of it — TLS and routing live on that separate VM.
#
# Covers:
#   - web:  /login/ reachable anonymously; the authenticated-only plugin
#           pages (Expirations report, Alerts, Email Servers, Exclude Rules)
#           are reachable only after a real session login (proves
#           LOGIN_REQUIRED enforcement AND that the UI routes resolve). The
#           netbox-lifecycle list is opened too, proving both plugins load
#           side by side.
#   - api:  POST -> GET -> PATCH -> DELETE round trip against
#           /api/plugins/techreport/emails/ (credentials: password required
#           with a username, kept on PATCH), an alert referencing it ("at
#           least one filter", protected e-mail server) and an exclude rule.
#           Everything is deleted again, so the showcase instance isn't left
#           with leftover test rows after a pass.
set -euo pipefail

: "${NETBOX_SUPERUSER_API_TOKEN:?NETBOX_SUPERUSER_API_TOKEN must be set}"
: "${NETBOX_SUPERUSER_API_KEY:?NETBOX_SUPERUSER_API_KEY must be set}"
: "${NETBOX_SUPERUSER_PASSWORD:?NETBOX_SUPERUSER_PASSWORD must be set}"

BASE_URL="${NETBOX_URL:-http://localhost:8084}"
API="$BASE_URL/api/plugins/techreport"
# The superuser's bootstrap token is a v2 token (netbox-docker's
# super_user.py default): Bearer <TOKEN_PREFIX><key>.<secret>, not
# "Authorization: Token <value>". TOKEN_PREFIX ('nbt_') is a fixed NetBox
# constant (users/constants.py), not configurable.
API_AUTH_HEADER="Authorization: Bearer nbt_${NETBOX_SUPERUSER_API_KEY}.${NETBOX_SUPERUSER_API_TOKEN}"
COOKIE_JAR="$(mktemp)"
RESPONSE_FILE="$(mktemp)"
trap 'rm -f "$COOKIE_JAR" "$RESPONSE_FILE"' EXIT

fail() {
  echo "SMOKE TEST FAILED: $1" >&2
  exit 1
}

expect_status() {
  # Optional 4th arg: path to the response body, echoed on failure so a
  # rejection reason (DRF's "detail" message, a validation error, etc.)
  # is visible directly in the CI log instead of just a bare status code.
  local description="$1" actual="$2" expected="$3" body_file="${4:-}"
  if [ "$actual" != "$expected" ]; then
    if [ -n "$body_file" ] && [ -s "$body_file" ]; then
      echo "Response body:" >&2
      cat "$body_file" >&2
    fi
    fail "$description — expected HTTP $expected, got $actual"
  fi
  echo "OK: $description ($actual)"
}

json_field() {
  # json_field <file> <python expression on `d`>
  python3 -c "import json, sys; d = json.load(open(sys.argv[1])); print($2)" "$1"
}

api_call() {
  # api_call <method> <url> [json body] -> prints the HTTP status, body in $RESPONSE_FILE
  local method="$1" url="$2" body="${3:-}"
  if [ -n "$body" ]; then
    curl -sS -o "$RESPONSE_FILE" -w '%{http_code}' -X "$method" "$url" \
      -H "$API_AUTH_HEADER" -H "Content-Type: application/json" -d "$body"
  else
    curl -sS -o "$RESPONSE_FILE" -w '%{http_code}' -X "$method" "$url" -H "$API_AUTH_HEADER"
  fi
}

#
# Web: anonymous /login/ + real session login + authenticated plugin pages
#

status=$(curl -sS -o /dev/null -w '%{http_code}' "$BASE_URL/login/")
expect_status "GET /login/ (anonymous)" "$status" "200"

curl -sS -c "$COOKIE_JAR" -o /dev/null "$BASE_URL/login/"
# Netscape cookie-jar format is tab-separated with the value as the last
# field; `|| true` stops a no-match `grep` (exit 1) from tripping `set -e`
# before the explicit check below can give a clearer error message.
csrf_token=$(grep 'csrftoken' "$COOKIE_JAR" | awk '{print $NF}' || true)
[ -n "$csrf_token" ] || fail "could not extract CSRF token from login page"

login_status=$(curl -sS -b "$COOKIE_JAR" -c "$COOKIE_JAR" -o /dev/null -w '%{http_code}' \
  -H "Referer: $BASE_URL/login/" \
  -H "X-CSRFToken: $csrf_token" \
  --data-urlencode "csrfmiddlewaretoken=$csrf_token" \
  --data-urlencode "username=admin" \
  --data-urlencode "password=$NETBOX_SUPERUSER_PASSWORD" \
  "$BASE_URL/login/")
# NetBox redirects (302) to the dashboard on a successful session login
expect_status "POST /login/ (session login)" "$login_status" "302"

for page in /plugins/techreport/expirations/ "/plugins/techreport/expirations/?type=contract" \
  /plugins/techreport/alerts/ /plugins/techreport/emails/ /plugins/techreport/exclude/ \
  /plugins/lifecycle/lifecycle/; do
  status=$(curl -sS -b "$COOKIE_JAR" -o /dev/null -w '%{http_code}' "$BASE_URL$page")
  expect_status "GET $page (authenticated session)" "$status" "200"
done

#
# API: POST -> GET -> PATCH -> DELETE against /api/plugins/techreport/emails/
#

status=$(api_call POST "$API/emails/" \
  '{"name": "smoke-mail", "email_from": "noreply-alerts@example.com", "server": "mail.example.com",
    "port": 587, "security": "starttls", "username": "smoke-user"}')
expect_status "POST $API/emails/ (username without password)" "$status" "400" "$RESPONSE_FILE"

status=$(api_call POST "$API/emails/" \
  '{"name": "smoke-mail", "email_from": "noreply-alerts@example.com", "server": "mail.example.com",
    "port": 587, "security": "starttls", "username": "smoke-user", "password": "smoke-password"}')
expect_status "POST $API/emails/" "$status" "201" "$RESPONSE_FILE"
mail_id=$(json_field "$RESPONSE_FILE" "d['id']")
mail_url="$API/emails/$mail_id/"

status=$(api_call GET "$mail_url")
expect_status "GET $mail_url" "$status" "200" "$RESPONSE_FILE"
# The superuser holds the "reveal" permission, so the credentials come back (the Report Agent needs them).
summary=$(json_field "$RESPONSE_FILE" "d['security']['value'], d['has_credentials'], d['password']")
[ "$summary" = "starttls True smoke-password" ] || fail "GET returned unexpected e-mail server: $summary"

status=$(api_call PATCH "$mail_url" '{"username": "smoke-user-2", "description": "Created by ci/scripts/smoke-test.sh"}')
expect_status "PATCH $mail_url (username only, password kept)" "$status" "200" "$RESPONSE_FILE"
kept=$(json_field "$RESPONSE_FILE" "d['username'], d['password']")
[ "$kept" = "smoke-user-2 smoke-password" ] || fail "PATCH did not keep the password: got '$kept'"

status=$(api_call PATCH "$mail_url" '{"password": ""}')
expect_status "PATCH $mail_url (clearing the password of a username)" "$status" "400" "$RESPONSE_FILE"

#
# API: alert using that e-mail server, exclude rule
#

status=$(api_call POST "$BASE_URL/api/dcim/manufacturers/" '{"name": "smoke-vendor", "slug": "smoke-vendor"}')
expect_status "POST /api/dcim/manufacturers/" "$status" "201" "$RESPONSE_FILE"
manufacturer_id=$(json_field "$RESPONSE_FILE" "d['id']")

status=$(api_call POST "$API/alerts/" \
  "{\"name\": \"smoke-alert\", \"email_settings\": $mail_id, \"alert_to\": \"person1@example.com\"}")
expect_status "POST $API/alerts/ (no filter)" "$status" "400" "$RESPONSE_FILE"

status=$(api_call POST "$API/alerts/" \
  "{\"name\": \"smoke-alert\", \"email_settings\": $mail_id, \"report_type\": \"contract\",
    \"alert_to\": \"person1@example.com, person2@example.com\", \"manufacturers\": [$manufacturer_id]}")
expect_status "POST $API/alerts/" "$status" "201" "$RESPONSE_FILE"
alert_id=$(json_field "$RESPONSE_FILE" "d['id']")
alert_summary=$(json_field "$RESPONSE_FILE" \
  "d['report_type']['value'], d['expiration_in'], d['repeat_warning'], d['alert_to'], 'password' in d['email_settings']")
[ "$alert_summary" = "contract 25 True person1@example.com,person2@example.com False" ] \
  || fail "alert not stored as expected: $alert_summary"

status=$(api_call DELETE "$mail_url")
expect_status "DELETE $mail_url (still used by an alert)" "$status" "409" "$RESPONSE_FILE"

status=$(api_call POST "$BASE_URL/api/tenancy/contacts/" '{"name": "smoke-requestor"}')
expect_status "POST /api/tenancy/contacts/" "$status" "201" "$RESPONSE_FILE"
contact_id=$(json_field "$RESPONSE_FILE" "d['id']")

status=$(api_call POST "$API/exclude/" \
  "{\"name\": \"smoke-exclude\", \"reason\": \"Smoke test\", \"requestor\": $contact_id,
    \"manufacturers\": [$manufacturer_id]}")
expect_status "POST $API/exclude/" "$status" "201" "$RESPONSE_FILE"
exclude_id=$(json_field "$RESPONSE_FILE" "d['id']")

for path in "plugins/techreport/exclude/$exclude_id" "tenancy/contacts/$contact_id" \
  "plugins/techreport/alerts/$alert_id" "plugins/techreport/emails/$mail_id" "dcim/manufacturers/$manufacturer_id"; do
  status=$(api_call DELETE "$BASE_URL/api/$path/")
  expect_status "DELETE /api/$path/" "$status" "204" "$RESPONSE_FILE"
done

echo "All smoke tests passed."
