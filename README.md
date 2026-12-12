# Secure API - DevSecOps showcase (app + observability)

FastAPI + Postgres + JWT auth, instrumented so the same metrics are available in
**Prometheus** (scrape `/metrics`) and **CloudWatch** (Embedded Metric Format on stdout).

## Run locally
```bash
cp .env.example .env            # fill JWT_SECRET (openssl rand -hex 32) and POSTGRES_PASSWORD
docker compose up --build
```
| What | Where |
|---|---|
| API docs | http://localhost:8000/docs |
| Prometheus | http://localhost:9090 (alerts at /alerts) |
| Grafana | http://localhost:3000 (admin / `GRAFANA_PASSWORD`), dashboard "Secure API" |

## Tests
```bash
pip install -r requirements.txt -r requirements-dev.txt
pytest --cov=app --cov-fail-under=80
ruff check .
```

## Monitoring backends
`METRICS_BACKEND` = `prometheus` | `cloudwatch` | `both` | `none`

| Metric | Prometheus | CloudWatch (namespace `DevSecOpsDemo`) |
|---|---|---|
| Requests | `http_requests_total{method,path,status}` | `RequestCount` by Service / StatusClass / Method+Path |
| Latency | `http_request_duration_seconds` (histogram) | `Latency` (ms, supports p95/p99) |
| In flight | `http_requests_in_progress` | - |
| Logins | `auth_login_attempts_total{result}` | `LoginAttempts` by Result |
| Item ops | `items_operations_total{operation}` | `ItemOperations` by Operation |

* **Prometheus on Kubernetes:** `deploy/k8s/app.yaml` includes a `ServiceMonitor`.
* **CloudWatch:** EMF lines are metrics once container logs reach CloudWatch Logs
  (ECS awslogs, or Fluent Bit / CloudWatch agent on EKS). Alarms: `infra/terraform/monitoring.tf`.
* `path` labels use the route template (`/items/{item_id}`), unknown URLs collapse to
  `unmatched`, so scanners cannot blow up metric cardinality.
* `/metrics` is unauthenticated: in the cluster, restrict it with a NetworkPolicy and
  do not route it through the public ingress.
* Logs are JSON with a `request_id` that is also returned as `X-Request-ID`.

## Security controls in the app
No default secrets (startup fails without `JWT_SECRET`), pinned JWT algorithm with required
`exp`/`sub`, bcrypt, constant-time-ish login for unknown users, per-user item isolation
(404 not 403), input validation, parameterised queries via SQLAlchemy, security headers,
non-root read-only container with all capabilities dropped.

## CI/CD pipeline (GitHub Actions)

`ci.yml` runs on every PR and push to `main`; `build.yml` is a reusable workflow it calls last.

```
PR / push --> gitleaks | ruff | pytest (80% gate) | Semgrep | CodeQL | Trivy fs + pip-audit | Checkov | hadolint
                                              |  all green
                                              v
              build image --> Trivy image gate (HIGH/CRITICAL) --> SBOM
                                              |  main only
                                              v
              OIDC to AWS --> push to ECR --> cosign sign + SBOM attestation --> cosign verify
```

### One-time setup
1. `cd infra/terraform && terraform init && terraform apply -var github_repo=<owner>/<repo>`
   If the role assumption fails with "Not authorized", print the real `sub` claim (see the debug step in the
   build workflow history) and pass it: `-var 'github_oidc_subject=repo:<owner>@<id>/<repo>@<id>:ref:refs/heads/main'`
   (add `-var create_oidc_provider=false` if the account already has the GitHub OIDC provider)
2. In the GitHub repo: **Settings > Secrets and variables > Actions > Variables** add
   `AWS_ROLE_ARN` (output `github_role_arn`), `AWS_REGION`, `ECR_REPOSITORY` (default `secure-api`).
   These are variables, not secrets: nothing sensitive is stored in GitHub.
3. **Settings > Branches**: protect `main`, require PRs and make every CI job a required check.
4. Enable Dependabot alerts, secret scanning and push protection (Settings > Code security).

Pull requests build and scan the image but never push or touch AWS.
