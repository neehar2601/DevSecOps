# Secure API: an end-to-end DevSecOps showcase

![CI/CD](https://github.com/neehar2601/DevSecOps/actions/workflows/ci.yml/badge.svg)

A small FastAPI service, with a built-in web UI, whose real purpose is to demonstrate a **secure delivery pipeline**:
every change is automatically tested, scanned and gated, and the container image that comes
out the other end is published through a keyless, least-privilege path and is **signed,
inventoried (SBOM) and traceable** back to the exact commit that built it.

The guiding rule for every control in this repository:

> It must be **visible** (shows up in a log, report or the Security tab), **enforced** (the
> pipeline fails when it finds a problem) and **explained** (the reason is written down).

---

## Contents
1. [What is in the repository](#1-what-is-in-the-repository)
2. [Architecture](#2-architecture)
3. [The pipeline, stage by stage](#3-the-pipeline-stage-by-stage)
4. [Why we chose this design (decision log)](#4-why-we-chose-this-design-decision-log)
5. [Security controls mapped to threats](#5-security-controls-mapped-to-threats)
6. [Evidence: the published image is signed and has an SBOM](#6-evidence-the-published-image-is-signed-and-has-an-sbom)
7. [Problems we hit and how we solved them](#7-problems-we-hit-and-how-we-solved-them)
8. [Monitoring: Prometheus and CloudWatch](#8-monitoring-prometheus-and-cloudwatch)
9. [Run it locally](#9-run-it-locally)
10. [Set up the pipeline on your own fork](#10-set-up-the-pipeline-on-your-own-fork)
11. [Known gaps and roadmap](#11-known-gaps-and-roadmap)

---

## 1. What is in the repository

```
.
├── app/                     FastAPI application (auth, items, metrics, logging)
│   └── static/              Web UI: index.html, app.js, styles.css (no build step)
├── tests/unit/              Unit tests (JWT edge cases, ownership, metrics, config, UI headers)
├── tests/frontend/          Browser-side tests for the UI (jsdom, run with node --test)
├── docker/Dockerfile        Multi-stage, non-root, patched final image
├── docker-compose.yml       Local stack: API, Postgres, Prometheus, Grafana
├── monitoring/              Prometheus config and alert rules, Grafana dashboard
├── deploy/k8s/app.yaml      Hardened Deployment, NetworkPolicy, ServiceMonitor
├── infra/terraform/         ECR + KMS, GitHub OIDC roles, ephemeral-test access, CloudWatch alarms
├── infra/ephemeral/         Short-lived EC2 test environment (created and destroyed per run)
├── .github/workflows/
│   ├── ci.yml               Security and quality gates, then calls build.yml
│   ├── build.yml            Build, scan, SBOM, push, sign, attest, verify
│   ├── ephemeral-test.yml   Terraform apply, test on EC2 via SSM, Terraform destroy
│   └── ephemeral-sweeper.yml Hourly cleanup of stale test instances
├── .github/dependabot.yml   Weekly update PRs (pip, Docker, Actions, Terraform)
├── requirements-lock.txt    Exact, pinned runtime dependencies
├── .trivyignore             Accepted vulnerabilities (reason + expiry required)
└── .gitleaks.toml           Secret-scanner configuration
```

## 2. Architecture

```mermaid
flowchart LR
  dev["Developer"] -->|"PR or push"| gh["GitHub"]
  gh --> gates
  subgraph gates["ci.yml gates (run in parallel)"]
    s1["gitleaks"]
    s2["ruff"]
    s3["pytest, 80% gate"]
    s7["Frontend tests"]
    s4["Semgrep and CodeQL"]
    s5["Trivy fs and pip-audit"]
    s6["Checkov and hadolint"]
  end
  gates -->|"all green"| img
  subgraph img["build.yml image job"]
    b1["Build, not pushed"] --> b2["Trivy image gate"] --> b3["SBOM"]
  end
  b3 -->|"main only, OIDC to AWS"| push["Push to ECR"]
  push --> sign["cosign sign and SBOM attestation"] --> ver["cosign verify"]
  ver --> eph["Ephemeral EC2 test: terraform apply, test, terraform destroy"]
```

| Layer | What we built | Main tools |
|---|---|---|
| Application | REST API, Postgres, JWT login, per-user items | FastAPI, SQLAlchemy, PyJWT, bcrypt |
| Observability | Prometheus `/metrics` and CloudWatch EMF, JSON logs, alerts, dashboard | prometheus-client, Grafana |
| CI gates | Secrets, lint, tests, SAST, dependencies, IaC, Dockerfile | gitleaks, ruff, pytest, Semgrep, CodeQL, Trivy, pip-audit, Checkov, hadolint |
| Image supply chain | Build, scan, SBOM, push, sign, attest, verify | Buildx, Trivy, Syft, cosign |
| AWS | ECR, KMS key, GitHub OIDC provider and push role, alarms | Terraform |
| Maintenance | Automated dependency and action updates | Dependabot |

## 3. The pipeline, stage by stage

Pull requests run everything up to the SBOM and **never touch AWS**. Only pushes to `main`
continue to publish.

| Stage | Tool | Fails the build on |
|---|---|---|
| Secrets | gitleaks (full history) | any leaked secret |
| Lint | ruff, including bandit-style rules | any finding or formatting drift |
| Unit tests | pytest + coverage | coverage below 80% |
| Frontend tests | jsdom behaviour tests, `npm audit` | any failing test, or a High npm advisory |
| SAST | Semgrep and CodeQL (Python and JavaScript) | any finding |
| Dependencies | Trivy filesystem scan, pip-audit | fixable HIGH or CRITICAL |
| IaC and workflows | Checkov | any failed check |
| Dockerfile | hadolint | warnings and above |
| Image | Trivy (report pass, then gate pass) | fixable HIGH or CRITICAL |
| Inventory | Syft SBOM (SPDX) | n/a (always produced) |
| Publish (main only) | OIDC login, push to ECR | n/a |
| Provenance (main only) | cosign sign, SBOM attestation, verify | verification failure |
| Ephemeral AWS test (main only) | Terraform, EC2, SSM, 27 smoke and hardening checks, OWASP ZAP API scan and UI crawl | any failed check or High ZAP alert in either scan; the instance is destroyed either way |

## 4. Why we chose this design (decision log)

| # | Decision | Why | Trade-off |
|---|---|---|---|
| 1 | GitHub Actions + AWS | GitHub issues OIDC tokens AWS accepts directly (no stored keys); SARIF results land in the Security tab | Tied to GitHub's ecosystem |
| 2 | Deliberately small app | The pipeline is the product; the app still has real attack surface (auth, ownership, SQL, input) for tests and scanners | Not a realistic business domain |
| 3 | Many layered gates | Each tool finds a different class of problem; none replaces another | More jobs and more tuning |
| 4 | Gates run in parallel, image job waits for all | Fast feedback, and a bad commit can never reach a registry | Image job starts only after the slowest gate |
| 5 | One reusable `build.yml` with a `push` flag | PRs get identical scanning without AWS access; one definition cannot drift | Slightly harder to read than one file |
| 6 | Build, scan, SBOM, **then** push | Nothing leaves the runner until it is clean; the push reuses the build cache so the scanned layers are the pushed layers | Builds the image twice (second is cached) |
| 7 | OIDC instead of access keys | No long-lived secret exists; the role trusts one repo's `main` branch, bound to its numeric ids | Needs one-time Terraform setup |
| 8 | Least-privilege IAM | Role can push to one ECR repo; the only `*` resource is `ecr:GetAuthorizationToken`, which AWS cannot scope | Debugging denials needs care |
| 9 | ECR: immutable tags, scan on push, KMS | A tag can never be repointed; encryption at rest with rotation | Tags include the run number so re-runs do not collide |
| 10 | Keyless cosign signing + SBOM attestation + provenance | No signing key to leak; proves which workflow built the image and what it contains | Verification needs cosign |
| 11 | One metrics API, two backends (Prometheus, CloudWatch EMF) | Requirement was either; EMF needs no SDK or extra IAM permissions | `/metrics` must be network-restricted |
| 12 | Pinned lockfile + Dependabot | What is tested is what ships; scanners read exact versions; updates still flow through the gates | Lockfile must be regenerated on bumps |
| 13 | Pin third-party actions by commit SHA (Trivy done, rest in progress) | A tag can be moved after review, a commit cannot | SHA bumps rely on Dependabot |
| 14 | Patch OS packages in the final image (`apt-get upgrade`) and bust the cache each run | Fixes exist; ignoring or lowering the gate would hide real issues; caching could otherwise keep stale packages | Builds are not bit-for-bit reproducible |
| 15 | Minimal Terraform first (ECR + OIDC only) | Everything needed for the first push, little cost, easy to debug; EKS comes later | Deploy stage not yet covered |
| 16 | Test the published image on a short-lived EC2 instance (Terraform apply, test, destroy) | Proves the exact digest works in real AWS (instance role pulling from ECR, IMDSv2, CloudWatch metric lines) before anything reaches EKS; the digest that passes is the one that gets promoted | Adds a few minutes and a few cents per run |
| 17 | Reach the instance through SSM, with no SSH, no key pair and no inbound rules | Nothing is exposed to the internet; tests run on the instance against localhost | Needs the SSM agent and outbound HTTPS |
| 18 | CI can launch and terminate tagged test instances but cannot create IAM | The instance role is created once by Terraform; the CI role is limited by region, tag, instance type and `iam:PassRole` of that single role | First run may reveal a missing permission |
| 19 | State stays local inside the single job; an hourly sweeper terminates stale test instances | Apply, test and destroy share one runner, so no state bucket is needed yet; the sweeper covers a runner that dies mid-run | Remote state (S3 with locking) is the better long-term answer |
| 20 | Every exception is documented in place | `.trivyignore` (reason, expiry), Checkov skips, hadolint ignore: a silent suppression looks the same as a missed finding | A little more writing |
| 21 | Run an OWASP ZAP API scan from the test instance, gating on High alerts | Attacks the running container with fuzzed requests built from its OpenAPI spec, over the private Docker network, so nothing is exposed | Unauthenticated for now, so protected routes are only probed at the door |
| 22 | The UI is plain HTML, CSS and JavaScript served by the API container | No Node build, no second image and no extra pipeline stage; the same signed image carries both API and UI | Fewer UI conveniences than a framework |
| 23 | Content-Security-Policy per route family (API, UI, dev-only docs) | The API keeps `default-src 'none'`; the UI allows only same-origin scripts and styles, with no inline code and no third parties | Three small policies to maintain |
| 24 | The access token lives in a JavaScript variable only | Nothing for an injected script to read from `localStorage` or cookies later; nothing to leave behind on a shared machine | Reloading the page signs you out |
| 25 | Swagger UI only in `dev` and `local` | It needs a CDN and inline code, which would weaken the policy; deployed environments do not need it | Use `/openapi.json` or a local run to browse the API |
| 26 | Test the UI's behaviour, not just its files | jsdom tests load the real `app.js`, drive login, add, edit and delete against a fake API, and prove that hostile content renders as text; a Python test bans dangerous APIs in the code | No real-browser end-to-end test yet |

## 5. Security controls mapped to threats

| Threat | Control |
|---|---|
| Secret committed to git | gitleaks on full history, `.env` git-ignored, app refuses to start without `JWT_SECRET` |
| Forged or replayed token | Pinned JWT algorithm, `exp` and `sub` required, tests for `alg=none`, tampering, expiry |
| User enumeration and brute force | Identical responses for unknown user and wrong password, equalised hashing time, failed-login metric and alert |
| Access to another user's data | Ownership checks on every item route; 404 instead of 403 so ids cannot be probed |
| SQL injection | Parameterised queries via SQLAlchemy; injection payload covered by a test |
| Vulnerable dependency or OS package | Trivy (filesystem and image), pip-audit, Dependabot |
| Misconfigured infrastructure | Checkov on Terraform, Kubernetes and Dockerfile; hadolint |
| Stolen cloud credentials | None exist: short-lived OIDC credentials, role limited to one repo's `main` branch and one ECR repo |
| Tampered or untrusted image | Immutable tags, signature and SBOM attestation, verification step; cluster-side enforcement still to do |
| Compromised third-party action | Least-privilege `GITHUB_TOKEN`, SHA pinning, Dependabot |
| Cross-site scripting through stored content | UI writes server data with `textContent` only; CSP forbids inline and third-party scripts; tests inject `<script>` and `<img onerror>` payloads and a lint test bans `innerHTML` and friends |
| Stolen session token | Token held in memory only (no `localStorage` or cookies); short expiry; the UI signs out on any 401 |
| Clickjacking and content sniffing | `frame-ancestors 'none'`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff` on every response |
| Container breakout and lateral movement | Non-root, read-only filesystem, dropped capabilities, restricted Pod Security, default-deny NetworkPolicy |

## 6. Evidence: the published image is signed and has an SBOM

After the pipeline pushed run 21 (`5720c98-21`) to ECR, the signature and the SBOM attestation
were verified from a developer machine, against the workflow's identity:

```bash
IMG=<account-id>.dkr.ecr.ap-south-1.amazonaws.com/secure-api@sha256:f866f7b9a34a06b45b30f96c976720dc83356fcd92e21b14162d0bda3448004e

cosign verify $IMG \
  --certificate-identity-regexp '^https://github.com/neehar2601/DevSecOps/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com

cosign verify-attestation --type spdxjson $IMG \
  --certificate-identity-regexp '^https://github.com/neehar2601/DevSecOps/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  | jq -r '.payload' | base64 -d | jq '.predicate.packages | length'
```

Result (trimmed):

```
Verification for <account-id>.dkr.ecr.ap-south-1.amazonaws.com/secure-api@sha256:f866f7b9... --
The following checks were performed on each of these signatures:
  - The cosign claims were validated
  - Existence of the claims in the transparency log was verified offline
  - The code-signing certificate was verified using trusted certificate authority certificates

Certificate subject:      https://github.com/neehar2601/DevSecOps/.github/workflows/build.yml@refs/heads/main
Certificate issuer URL:   https://token.actions.githubusercontent.com
GitHub Workflow Trigger:  push
GitHub Workflow SHA:      5720c9871463ee5355ad43ce10c80278c575ca21
GitHub Workflow Name:     CI/CD
GitHub Workflow Repository: neehar2601/DevSecOps
GitHub Workflow Ref:      refs/heads/main
130                        <- packages listed in the SBOM
```

What this proves:

- **Origin:** the image was signed by `build.yml` on the `main` branch of this repository, triggered by a push, at commit `5720c98`, which matches the image tag.
- **Integrity:** the signature is recorded in the public transparency log and the certificate chains to a trusted authority.
- **Contents:** the attached SBOM lists 130 packages, so every component in the image can be inventoried and re-checked against future vulnerability data.
- **No signing key exists** to steal: the signature identity is the workflow itself.

In ECR each build leaves a tagged image plus `sha256-<digest>.sig` (signature) and
`sha256-<digest>.att` (SBOM attestation) entries. Deploy by **digest**, not by tag.

## 7. Problems we hit and how we solved them

| Problem | Root cause | Fix and lesson |
|---|---|---|
| App unreachable on port 8000 | Postgres only reads its password when it first creates the volume; an older volume had a different one | `docker compose down -v`. DB settings were later split into host/user/password parts so special characters are safe |
| Checkov flagged our own manifests | Default namespace, no NetworkPolicy, secrets as env vars, KMS policy `*` | Added namespace + Pod Security + NetworkPolicy; documented skips with reasons. Skip comments must sit inside the Terraform block |
| `trivy-action@0.28.0` not found | Tag chosen from memory; the project now uses `v`-prefixed tags after re-issuing a compromised release | Looked up the release, pinned to the v0.36.0 commit SHA. Verify versions from the source |
| Trivy gate failed with no visible reason | Output was SARIF written to a file | Two passes: SARIF report (never fails) and a table-format gate. A gate must explain its failures |
| 9 HIGH findings in the base image | glibc, OpenSSL and zstd packages in `python:3.12-slim` lacked published fixes | `apt-get upgrade` in the final stage, documented hadolint exception, `CACHE_BUST` build arg so the layer is never served stale |
| `Not authorized to perform sts:AssumeRoleWithWebIdentity` | The OIDC `sub` claim contained numeric owner and repo ids, not just names | Printed the real claims, set the trust policy via a `github_oidc_subject` variable. Observe the real input instead of re-reading config |
| ECR push denied | `ECR_REPOSITORY` held the full URL, so the image path contained the registry host twice | Set it to `secure-api` (name only). Read the resource in an IAM error, not just the action |

## 8. Monitoring: Prometheus and CloudWatch

`METRICS_BACKEND` = `prometheus` | `cloudwatch` | `both` | `none`

| Metric | Prometheus | CloudWatch (namespace `DevSecOpsDemo`) |
|---|---|---|
| Requests | `http_requests_total{method,path,status}` | `RequestCount` by Service / StatusClass / Method+Path |
| Latency | `http_request_duration_seconds` (histogram) | `Latency` in ms (p95 and p99 available) |
| In flight | `http_requests_in_progress` | none |
| Logins | `auth_login_attempts_total{result}` | `LoginAttempts` by Result |
| Item operations | `items_operations_total{operation}` | `ItemOperations` by Operation |

- **Prometheus:** scrape `GET /metrics`. On Kubernetes, `deploy/k8s/app.yaml` includes a `ServiceMonitor`.
- **CloudWatch:** metrics are written as Embedded Metric Format lines on stdout and become metrics once
  container logs reach CloudWatch Logs. Alarms (5xx, p95 latency, failed logins) are in
  `infra/terraform/monitoring.tf`.
- Path labels use the route template (`/items/{item_id}`) and unknown URLs collapse to `unmatched`,
  so scanners cannot create unlimited label values.
- `/metrics` is unauthenticated: restrict it with a NetworkPolicy and keep it off the public ingress.

## 9. Run it locally

```bash
cp .env.example .env     # set JWT_SECRET (openssl rand -hex 32) and POSTGRES_PASSWORD
docker compose up --build
```

| What | Where |
|---|---|
| Web UI (register, sign in, manage items) | http://localhost:8000/ |
| API docs (dev and local only) | http://localhost:8000/docs |
| Prometheus (alerts at `/alerts`) | http://localhost:9090 |
| Grafana, dashboard "Secure API - Service & Security" | http://localhost:3000 (user `admin`, password from `GRAFANA_PASSWORD`, default `change-me-locally`) |

### The web UI
A single page served by the API: create an account or sign in, add, edit and delete items, and see
live API and database status in the header. It supports light and dark mode and works on phones.
Sessions are deliberately kept in memory only, so reloading the page signs you out.

Tests and lint:

```bash
pip install -r requirements-lock.txt -r requirements-dev.txt
pytest --cov=app --cov-fail-under=80
(cd tests/frontend && npm ci --ignore-scripts && npm test)
ruff check . && ruff format --check .
```

If the API cannot reach Postgres after you change `POSTGRES_PASSWORD`, delete the old volume with
`docker compose down -v`; Postgres only applies the password when it first creates its data.

## 10. Set up the pipeline on your own fork

1. **AWS resources** (needs your own AWS credentials once):
   ```bash
   cd infra/terraform
   terraform init
   terraform apply \
     -var github_repo=<owner>/<repo> \
     -var 'github_oidc_subject=repo:<owner>@<owner id>/<repo>@<repo id>:ref:refs/heads/main'
   ```
   The `sub` claim format depends on the repository; omit `github_oidc_subject` to use the classic
   `repo:<owner>/<repo>:ref:refs/heads/main` form, and if role assumption fails with "Not authorized"
   print the real claims from a workflow run. Add `-var create_oidc_provider=false` if the account
   already has the GitHub OIDC provider.
2. **GitHub variables** (Settings, Secrets and variables, Actions, Variables; these are not secrets):
   `AWS_ROLE_ARN` (Terraform output `github_role_arn`), `AWS_REGION`, and `ECR_REPOSITORY`
   (the repository **name only**, `secure-api`). For the ephemeral test stage add
   `AWS_EPHEMERAL_ROLE_ARN` (output `ephemeral_role_arn`) and `EPHEMERAL_INSTANCE_PROFILE`
   (output `ephemeral_instance_profile`). The test stage needs a **default VPC** in the region
   and uses an x86_64 image (the pipeline builds on an x86_64 runner).
3. **Protect `main`:** require pull requests and make every CI job a required status check.
   Without this the gates are only advisory.
4. **Turn on** Dependabot alerts and security updates, secret scanning and push protection
   (Settings, Code security).

## 11. Known gaps and roadmap

Honest list of what is **not** done yet:

- Branch protection and required checks (until enabled, gates are advisory).
- Most GitHub Actions are tag-pinned, not SHA-pinned (Trivy already is).
- The ECR lifecycle rule counts images, and each build leaves five entries (image, two child
  manifests, signature, attestation), so 30 covers only a few builds and could expire a signature.
  Switch it to age-based expiry (for example 90 days).
- No rate limiting on `/auth/login` (an attack is detected by the alert, not blocked) and no
  Alertmanager, so nobody is notified.
- The ZAP scan is unauthenticated (protected routes answer 401) and uses the floating `zaproxy:stable` tag; authenticated scanning, a pinned ZAP digest and exporting the HTML report (for example to S3) are follow-ups. No separate integration test suite yet.
- The "tests passed" attestation on the image digest is not built: ECR immutable tags reject appending a second attestation to the same digest, so it needs OCI referrers or GitHub's attestation store instead.
- No EKS deployment yet; the next step is promoting the tested digest to the cluster.
- The UI is tested in jsdom, not a real browser: a Playwright end-to-end test and an automated accessibility check are still to do. ZAP scans the UI unauthenticated, so the signed-in screens are not crawled.
- Nothing in a cluster verifies signatures yet (planned: Kyverno).
- Terraform state is local. The ephemeral stage keeps it inside one job (an hourly sweeper covers orphans); the persistent stack should move to an S3 backend with locking, with `terraform plan` on pull requests.
- Pre-commit hooks (gitleaks, ruff, hadolint) are designed but not yet committed.

Planned next: EKS with ArgoCD staging deploy, OWASP ZAP against it, Kyverno policy admitting only
images signed by this workflow, a STRIDE threat model, and demo PRs from a deliberately vulnerable
branch showing the pipeline blocking each class of problem.
