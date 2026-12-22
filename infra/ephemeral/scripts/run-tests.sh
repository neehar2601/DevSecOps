#!/usr/bin/env bash
# Runs ON the ephemeral EC2 instance (sent through SSM by ephemeral-test.yml).
# Pulls the image BY DIGEST, starts it next to a throwaway Postgres and runs smoke and
# security checks. Exit code 0 means every check passed.
set -uo pipefail
export HOME="${HOME:-/root}"
: "${IMAGE_REF:?IMAGE_REF is required (registry/repo@sha256:...)}"

FAILS=0
pass() { echo "PASS  $1"; }
fail() { echo "FAIL  $1"; FAILS=$((FAILS + 1)); }
expect() { # expect "description" wanted actual
  if [ "$3" = "$2" ]; then pass "$1"; else fail "$1 (expected $2, got $3)"; fi
}
has() { # has "description" "text" "fixed string"
  if grep -qiF -- "$3" <<<"$2"; then pass "$1"; else fail "$1"; fi
}
code() { curl -s -o /dev/null -w '%{http_code}' "$@"; }

cleanup() {
  docker rm -f api db >/dev/null 2>&1 || true
  docker network rm app-net >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "== waiting for instance bootstrap"
cloud-init status --wait >/dev/null 2>&1 || true
for _ in $(seq 1 60); do docker info >/dev/null 2>&1 && break; sleep 2; done
docker info >/dev/null 2>&1 || { echo "FAIL  docker is not available"; exit 1; }

echo "== pulling image"
REGISTRY="${IMAGE_REF%%/*}"
REGION="$(echo "$REGISTRY" | cut -d. -f4)"
aws ecr get-login-password --region "$REGION" \
  | docker login --username AWS --password-stdin "$REGISTRY" >/dev/null 2>&1 \
  || { echo "FAIL  ECR login with the instance role"; exit 1; }
docker pull -q "$IMAGE_REF" >/dev/null || { echo "FAIL  image pull by digest"; exit 1; }
pass "image pulled by digest using the instance role"

echo "== starting Postgres and the API"
PGPASS="$(openssl rand -hex 16)"
JWT="$(openssl rand -hex 32)"
docker network create app-net >/dev/null
docker run -d --name db --network app-net \
  -e POSTGRES_USER=app -e POSTGRES_DB=app -e POSTGRES_PASSWORD="$PGPASS" \
  postgres:16-alpine >/dev/null
# the first start runs a temporary server, then restarts: wait for the second "ready" line
for _ in $(seq 1 60); do
  [ "$(docker logs db 2>&1 | grep -c 'ready to accept connections')" -ge 2 ] && break
  sleep 2
done
docker run -d --name api --network app-net -p 127.0.0.1:8000:8000 \
  --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges \
  -e JWT_SECRET="$JWT" -e DB_HOST=db -e DB_USER=app -e DB_NAME=app -e DB_PASSWORD="$PGPASS" \
  -e METRICS_BACKEND=both -e ENVIRONMENT=ephemeral-test \
  "$IMAGE_REF" >/dev/null
for _ in $(seq 1 60); do curl -fsS http://127.0.0.1:8000/health >/dev/null 2>&1 && break; sleep 1; done

B=http://127.0.0.1:8000
J='content-type: application/json'

echo "== health"
expect "GET /health returns 200" 200 "$(code "$B/health")"
expect "GET /ready returns 200 (database reachable)" 200 "$(code "$B/ready")"
HDRS="$(curl -s -D - -o /dev/null "$B/health")"
has "security header X-Content-Type-Options: nosniff" "$HDRS" "x-content-type-options: nosniff"
has "security header X-Frame-Options: DENY" "$HDRS" "x-frame-options: DENY"

echo "== frontend"
UI_HDRS="$(curl -s -D - -o /dev/null "$B/")"
expect "GET / serves the UI (200)" 200 "$(code "$B/")"
has "UI is served as HTML" "$UI_HDRS" "content-type: text/html"
has "UI policy allows only same-origin scripts" "$UI_HDRS" "script-src 'self'"
expect "static JavaScript is served (200)" 200 "$(code "$B/static/app.js")"
expect "interactive API docs are disabled outside dev (404)" 404 "$(code "$B/docs")"

echo "== authentication and authorisation"
U1="user$RANDOM"; P1="$(openssl rand -hex 12)"
U2="user$RANDOM"; P2="$(openssl rand -hex 12)"
expect "register returns 201" 201 "$(code -XPOST "$B/auth/register" -H "$J" -d "{\"username\":\"$U1\",\"password\":\"$P1\"}")"
code -XPOST "$B/auth/register" -H "$J" -d "{\"username\":\"$U2\",\"password\":\"$P2\"}" >/dev/null
T1="$(curl -s -XPOST "$B/auth/login" -H "$J" -d "{\"username\":\"$U1\",\"password\":\"$P1\"}" | jq -r .access_token)"
T2="$(curl -s -XPOST "$B/auth/login" -H "$J" -d "{\"username\":\"$U2\",\"password\":\"$P2\"}" | jq -r .access_token)"
if [ -n "$T1" ] && [ "$T1" != "null" ]; then pass "login returns a token"; else fail "login returns a token"; fi
expect "wrong password returns 401" 401 "$(code -XPOST "$B/auth/login" -H "$J" -d "{\"username\":\"$U1\",\"password\":\"wrong-password-1\"}")"
expect "/items without a token returns 401" 401 "$(code "$B/items")"
expect "/items with a garbage token returns 401" 401 "$(code "$B/items" -H 'Authorization: Bearer garbage')"

CREATE="$(curl -s -w '\n%{http_code}' -XPOST "$B/items" -H "$J" -H "Authorization: Bearer $T1" -d '{"title":"smoke"}')"
ID="$(echo "$CREATE" | head -n1 | jq -r .id)"
expect "create item returns 201" 201 "$(echo "$CREATE" | tail -n1)"
expect "owner can read the item" 200 "$(code "$B/items/$ID" -H "Authorization: Bearer $T1")"
expect "another user cannot read the item (404)" 404 "$(code "$B/items/$ID" -H "Authorization: Bearer $T2")"
expect "owner can delete the item" 204 "$(code -XDELETE "$B/items/$ID" -H "Authorization: Bearer $T1")"

echo "== observability"
METRICS="$(curl -s "$B/metrics")"
has "Prometheus: http_requests_total is exposed" "$METRICS" "http_requests_total"
has "Prometheus: failed logins are counted" "$METRICS" 'auth_login_attempts_total{result="bad_credentials"}'
LOGS="$(docker logs api 2>&1)"
has "CloudWatch: EMF metric lines are in the container logs" "$LOGS" '"CloudWatchMetrics"'
has "logs are JSON with a request_id" "$LOGS" '"request_id"'

echo "== container and instance hardening"
expect "container runs as non-root (uid 10001)" 10001 "$(docker exec api id -u)"
if docker exec api sh -c 'touch /srv/x' >/dev/null 2>&1; then fail "container filesystem is read-only"; else pass "container filesystem is read-only"; fi
expect "host metadata service requires a token (IMDSv2)" 401 "$(code --max-time 3 http://169.254.169.254/latest/meta-data/)"
if docker exec api python -c "import urllib.request as u; u.urlopen('http://169.254.169.254/latest/meta-data/', timeout=3)" >/dev/null 2>&1; then
  fail "container cannot reach the instance metadata service"
else
  pass "container cannot reach the instance metadata service"
fi

echo "== DAST: OWASP ZAP (unauthenticated): API scan, then a crawl of the UI"
# Pin this to an image digest once you have chosen a version (a floating tag can change).
ZAP_IMAGE="${ZAP_IMAGE:-ghcr.io/zaproxy/zaproxy:stable}"
mkdir -p /tmp/zap && chmod 777 /tmp/zap
zap_high() { # zap_high <report.json> <label>: print alerts, echo the High count
  echo "ZAP alerts for $2 (risk and name):" >&2
  jq -r '(.site // [])[].alerts[]? | "  [\(.riskdesc)] \(.name) (\(.instances | length) instance(s))"' "$1" >&2
  jq '[(.site // [])[].alerts[]? | select((.riskcode | tonumber) >= 3)] | length' "$1"
}
if docker pull -q "$ZAP_IMAGE" >/dev/null 2>&1; then
  docker run --rm --network app-net -v /tmp/zap:/zap/wrk:rw "$ZAP_IMAGE" \
    zap-api-scan.py -t http://api:8000/openapi.json -f openapi -J zap-api.json -r zap-api.html -I \
    >/tmp/zap/console-api.log 2>&1 || true
  docker run --rm --network app-net -v /tmp/zap:/zap/wrk:rw "$ZAP_IMAGE" \
    zap-baseline.py -t http://api:8000/ -J zap-ui.json -r zap-ui.html -m 1 -I \
    >/tmp/zap/console-ui.log 2>&1 || true
  for scan in api ui; do
    if [ -s "/tmp/zap/zap-$scan.json" ]; then
      expect "ZAP ($scan) found no High-risk alerts" 0 "$(zap_high "/tmp/zap/zap-$scan.json" "$scan")"
    else
      fail "ZAP ($scan) produced no report"
      tail -n 30 "/tmp/zap/console-$scan.log"
    fi
  done
else
  fail "ZAP image could not be pulled"
fi

echo
if [ "$FAILS" -ne 0 ]; then
  echo "RESULT: $FAILS check(s) failed. Last API log lines:"
  docker logs --tail 40 api 2>&1 || true
  exit 1
fi
echo "RESULT: all checks passed for $IMAGE_REF"
