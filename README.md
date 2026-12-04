# HealthAlert

HealthAlert is a source-linked healthcare-facility directory and hospital-managed service-request system for Kigali, Rwanda. It supports patient requests for beds, ambulance assistance, and appointments; authorised hospital staff review and respond to requests, with reported resources updated from those decisions.

HealthAlert is not connected to hospital information systems, emergency dispatch, or live ambulance tracking. Resource figures are shown only after an authorised account reports them. A public ambulance request does not dispatch a vehicle. Patients should use official emergency channels for urgent care and must not rely on this service as a substitute for emergency response.

## What the system does

- Lists 110 source-linked Kigali facilities in the current snapshot: 11 Ministry-listed hospitals and 99 additional entries from the Rwanda Military Medical Insurance (MMI) private-provider directory. Facility categories, district counts, search, type/service filters, and alphabetical ordering are available.
- Shows bed, staffing, ambulance, and appointment capacity as unreported until a hospital account submits a report. Resource reports display their update time and responsible account.
- Provides public bed, ambulance, and appointment requests, random reference numbers, phone-verified tracking, and patient cancellation while a request remains eligible.
- Provides hospital-scoped staff dashboards for request review, approval, rejection, information requests, appointment rescheduling, status updates, ambulance assignment/return, and bed, medical-staff, and ambulance reporting.
- Reserves beds and appointment slots atomically when approved. A bed reservation can be moved to occupied when admission begins and is released on cancellation, completion, or expiry. Ambulances remain assigned/responding until authorised staff confirm return.
- Records resource and request changes in an audit log and creates in-app notifications. Optional SMTP email and HTTPS SMS delivery report `sent` only after a successful send; unconfigured channels are not described as sent.
- Uses Flask REST APIs, responsive HTML/CSS/JavaScript, locked atomic JSON files, signed sessions, CSRF protection, role-based access, hashed passwords, and optional Docker Compose/Kubernetes deployments.

## Website and portal pages

The public website is organized into dedicated pages that share the same header, navigation, responsive styling, and footer:

| Page | Route | Main functions |
|---|---|---|
| Home | `/` | Directory summary and shortcuts to services |
| Find hospitals | `/hospitals` | Search and filter facilities by district, type, and service |
| Hospital details | `/hospitals/<hospital_id>` | Verified profile, source links, reported resources, and service requests |
| Resource availability | `/resources` | Filter hospital-reported beds, staff, and ambulances; check configured appointment slots |
| Request services | `/requests` | Submit appointment, bed, or ambulance requests |
| Track request | `/track` | Phone-verified request status and notification history |
| Emergency help | `/emergency` | Government-sourced emergency contacts and urgent guidance |
| First aid | `/first-aid` | Source-linked guidance topics |

The secure administration portal is separate from the public directory. Super Administrators sign in at `/admin`; hospital accounts use `/hospital` and remain restricted to their assigned facility. The administration sidebar links to existing hospital, resource, account, request, notification, settings, and audit-log functions. Public resource values remain “Not reported” until an authorised hospital account submits them.

## Data integrity and privacy

The 11 public hospital records are from the [Rwanda Ministry of Health hospital directory](https://www.moh.gov.rw/affiliates-teaching-hospitals/hospitals). The other 99 entries are sourced from the institutional [MMI private health facilities directory](https://www.mmi.gov.rw/partners/private-health-facilities/); its listings are not proof of current operation or legal registration. The snapshot was checked on 4 December 2026 and contains 49 Gasabo, 28 Kicukiro, and 33 Nyarugenge records. Each record links to its source and has a check date. Unpublished address, cell, website, service, and operating information remains unreported rather than inferred. This is not a live feed; confirm current information with the facility.

The public Ministry/RBC facility-registry interface did not provide an accessible unauthenticated dataset during this work. HealthAlert therefore labels MMI records as provider-directory listings and does not present them as independently verified licensure records. The directory is a dated snapshot, not an authoritative facility register.

To refresh the MMI snapshot, run `python3 scripts/import_mmi_facilities.py` from the project root. The importer downloads the public provider pages, keeps only Kigali locations and clinical provider categories, preserves source provenance, and merges without replacing existing facility records. Review the source and resulting counts before deploying the updated seed.

Emergency numbers are based on the [Rwanda Government emergency directory](https://www.gov.rw/emergency). First-aid information is attributed to the [American Red Cross first-aid steps](https://www.redcross.org/take-a-class/first-aid/performing-first-aid/first-aid-steps), [wounds](https://www.redcross.org/take-a-class/resources/learn-first-aid/wounds), and [burns](https://www.redcross.org/take-a-class/resources/learn-first-aid/burns) guidance.

Patient request data is stored in the JSON data directory and should be treated as sensitive. Tracking requires both a cryptographically random reference number and the submitting phone number; the tracking API does not return patient name or phone. The stored phone digest is HMAC-keyed with `SECRET_KEY`. Limit access to the host, protect backups, rotate credentials, and use TLS before handling real patient information. The current JSON-backed deployment is designed for a small, single-node service, not production healthcare operations. Before handling real patient information, establish approved privacy, clinical, legal, availability, and data-retention controls.

## Architecture

```text
Public patient / hospital staff browser
  ├── Responsive HTML, CSS and same-origin JavaScript
  └── Flask REST API (/api/*)
        ├── Source-linked Kigali facility snapshot
        ├── Reported bed/staff/ambulance resources (JSON)
        ├── Hospital-scoped accounts and patient requests (JSON)
        └── POSIX flock + atomic replacement + audit log

Compose: browser -> loopback Nginx -> Flask/Gunicorn -> named JSON volume
Kubernetes lab: local port-forward -> ClusterIP Service -> Pods -> local JSON PVC
```

## Requirements

- Ubuntu/Linux with Python 3.10+ and `venv` for local development.
- Docker Engine/Desktop and Docker Compose v2 for Compose.
- `kubectl` and `kind` for the supplied single-node Kubernetes lab.
- `curl`, `flock`, and `tar` for health checks and backups.

## Local setup

```bash
git clone <your-healthalert-repository-url>
cd healthalert
chmod +x scripts/*.sh
./scripts/setup.sh
.venv/bin/python scripts/set_admin_password.py
```

The setup script creates a virtual environment and a private `.env` file based on `.env.example`, then generates `SECRET_KEY` if needed. The password helper prompts without echoing and saves the initial administrator password in the ignored, mode-0600 `.env`. The application creates `admin@healthalert.rw` as Super Administrator on first start if no active super administrator exists; passwords are stored as Werkzeug scrypt hashes. Never commit `.env` or share its contents.

Load environment variables and start the application:

```bash
set -a
source .env
set +a
.venv/bin/python run.py
```

Open `http://127.0.0.1:5000`. Run tests with:

```bash
.venv/bin/python -m pytest -q
```

Test fixtures use temporary storage and test-only credentials.

## Administrator and hospital staff onboarding

Sign in at `/admin` using the configured initial administrator email and password. Change passwords through the account interface. The Super Administrator can create Hospital Administrator or Hospital Staff accounts and assign each to a registered hospital. A Hospital Administrator may create Hospital Staff only for their own hospital. Accounts with a generated temporary password must change it before using protected APIs.

Account administration API:

| Method and path | Purpose |
|---|---|
| `POST /api/auth/login` | Sign in; returns a CSRF token and public account details |
| `POST /api/auth/logout` | Sign out; requires the CSRF header |
| `PUT /api/auth/password` | Change the signed-in account password |
| `POST /api/admin/accounts` | Create a hospital account; super admin or hospital admin |
| `GET /api/admin/accounts` | List permitted accounts |
| `POST /api/admin/accounts/<account_id>/reset-password` | Issue a time-limited reset token |
| `POST /api/auth/password/reset` | Complete password reset with email, token, and new password |

Reset tokens are returned only to an authorised account administrator so they can be delivered through an approved out-of-band channel. The app does not claim to send password-reset emails.

For an older deployment that has only `ADMIN_USERNAME` and `ADMIN_PASSWORD_HASH`, the one-time bootstrap can import that hash under `ADMIN_EMAIL` and requires a password change at next sign-in. This compatibility path never needs or logs the legacy plaintext password. Fresh installs should set `ADMIN_EMAIL` and `ADMIN_INITIAL_PASSWORD` and should not configure legacy variables.

## Patient request and tracking workflow

Before a state-changing browser request, obtain a session-bound token from `GET /api/security/csrf` and pass it in `X-CSRF-Token`.

| Method and path | Purpose |
|---|---|
| `POST /api/requests/beds` | Submit a bed request for a selected hospital and category |
| `POST /api/requests/ambulances` | Ask a hospital to respond; destination may be unassigned |
| `POST /api/requests/appointments` | Submit an appointment request |
| `GET /api/requests/<reference_number>` | Track using `X-Request-Phone` with the submitting phone |
| `POST /api/requests/<reference_number>/cancel` | Cancel an eligible request using the same phone verification |

The public interface provides the ambulance non-dispatch warning and first-aid/emergency information. Bed and ambulance destination requests are limited to facilities classified by the source as hospitals; appointment requests may target other listed providers. The API validates required fields, district/hospital matching, phone numbers, request dates, bed category, and people count. Do not send sensitive medical records in additional information.

## Hospital request management

Hospital staff sign in at `/hospital`. Their account is linked to one hospital and cannot list, view, decide, or update another hospital's requests or resources. Super Administrators must select a hospital when using hospital resource APIs.

| Method and path | Purpose |
|---|---|
| `GET /api/admin/requests?type=&status=` | List requests within the signed-in hospital scope |
| `GET /api/admin/requests/<request_id>` | View one in-scope request |
| `PUT /api/admin/requests/<request_id>/approve` | Approve and reserve available resources |
| `PUT /api/admin/requests/<request_id>/reject` | Reject with a required reason and notify the patient |
| `PUT /api/admin/requests/<request_id>/information` | Ask the patient for more information |
| `PUT /api/admin/requests/<request_id>/reschedule` | Reschedule an approved appointment |
| `PUT /api/admin/requests/<request_id>/status` | Update review, progress, completion, or cancellation |
| `PUT /api/hospital/resources/beds` | Report total/occupied and ICU/emergency bed counts |
| `PUT /api/hospital/resources/medical-staff` | Report doctors, nurses, specialists, and optional department counts |
| `PUT /api/hospital/resources/ambulances` | Report fleet status or confirm an assigned vehicle's return |
| `PUT /api/hospital/resources/appointments` | Configure per-department appointment capacity |
| `GET /api/hospital/resources` | View in-scope resource totals and reports |
| `GET /api/notifications` | List notifications in the hospital scope |
| `PUT /api/notifications/<notification_id>/read` | Mark a staff notification read |

Approvals serialize with resource reads/writes under the shared file lock, so concurrent approvals cannot spend the same remaining capacity. Failed mutations do not replace the source JSON file.

## Public API

| Method and path | Purpose |
|---|---|
| `GET /api/health` | Application health and directory source date |
| `GET /api/summary` | Facility and reported-resource summary |
| `GET /api/hospitals?q=&district=&type=&service=` | Search/filter the source-linked directory; results are alphabetical |
| `GET /api/hospitals/<hospital_id>` | Facility detail and reported resources |
| `GET /api/beds` | Hospital bed reports plus active reservations |
| `GET /api/medical-staff` | Staff reports or `not_reported` state |
| `GET /api/ambulances` | Fleet report plus active assignments |
| `GET /api/appointments/availability` | Configured appointment availability for a future slot |
| `GET /api/emergency-contacts` | Source-backed emergency numbers |
| `GET /api/first-aid` | Attributed general safety information |

API errors use `{"error":{"code":"...","message":"..."}}`. Resource fields are never filled with estimates when no report exists.

## Environment and optional notifications

`.env.example` lists required administrator variables and optional notification settings:

- `ADMIN_EMAIL`, `ADMIN_INITIAL_PASSWORD`, and `SECRET_KEY` are required for a fresh local/Compose installation. A one-time legacy hash import is available only for existing deployments that still have both old administrator variables.
- Free Gmail SMTP delivery uses `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`, and `SMTP_USE_TLS=true`. Set `SMTP_USERNAME` and `SMTP_FROM` to the sending Gmail address and `SMTP_PASSWORD` to a Google App Password, not the normal Google account password. App Passwords require 2-Step Verification; see [Google's App Password instructions](https://support.google.com/accounts/answer/185833). Paste the generated App Password without spaces.
- For a new installation, copy `.env.example` to `.env` and replace the Gmail placeholders; on an existing installation, add or update those settings in `.env`. Restart the Compose app after changing its environment. Keep `.env` private; it is excluded from Git. For Kubernetes, provide the SMTP values through `.env` and regenerate/apply the existing `healthalert-secrets` Secret. Never commit an App Password or paste it into source files.
- Email is optional and is sent only to patients who supplied an email address. HealthAlert records `sent` only after SMTP accepts the message; missing configuration or delivery errors leave the in-app notification available and do not claim delivery. A free Gmail account is subject to Google's sending limits and policies and is not an emergency dispatch or guaranteed-delivery service.
- Configure `SMS_PROVIDER_URL` and `SMS_PROVIDER_TOKEN` for a provider that accepts the application's HTTPS JSON request format.

If a channel is missing or delivery fails, the notification records that status and keeps the in-app notice. Never infer successful delivery from configuration alone.

Hospital Administrators and Hospital Staff can submit hospital-confirmed doctor, nurse, and specialist on-duty counts from the hospital dashboard's **Medical staff on duty** form. Reports are timestamped, attributed to the signed-in account, audited, and reflected in the public resource dashboard. Until a hospital submits a report, the public value remains **Not reported**.

## JSON data, Linux permissions, and audit

On first start, missing source JSON files are copied from `app/seed_data/` to `DATA_DIR`. A versioned, locked migration appends newly seeded facilities to an existing non-demo directory while preserving custom records and deduplicating by name and administrative location. The store uses a process-shared POSIX `flock`, temporary files, `fsync`, and atomic replacement for writes. The data directory is created as mode `0750`; JSON files and audit log are mode `0640`. Mutations record timestamp, actor, action, resource, and identifier in `audit.log`.

The migration replaces the clearly marked former fictional facility dataset and removes its associated fabricated resource records:

```bash
sudo ./scripts/provision_linux.sh
id healthalert
stat -c '%A %U:%G %n' /var/lib/healthalert /var/lib/healthalert/data
```

Configure `.service.env` before installing the systemd unit:

```bash
sudo ./scripts/install_linux_service.sh
systemctl is-active healthalert.service
systemctl status healthalert.service --no-pager
curl -i http://127.0.0.1:5000/api/health
```

Health check and backup:

```bash
HEALTHALERT_URL=http://127.0.0.1:5000 ./scripts/health_check.sh
sudo ./scripts/backup.sh /var/lib/healthalert/data /var/backups/healthalert
tar -tzf /var/backups/healthalert/healthalert-*.tar.gz
```

Protect backups as sensitive data and test restore procedures separately.

## Docker and Docker Compose

Create and configure `.env`, then run:

```bash
docker compose config
docker compose up --build --detach
docker compose ps
curl -i http://127.0.0.1:8080/api/health
docker compose logs --tail=50 app nginx
```

The public port is bound to loopback only (8080 by default; change `HEALTHALERT_HTTP_PORT` if that port is occupied). Nginx proxies to Flask on a private bridge; JSON data persists in the `healthalert-data` named volume. The Flask container runs as UID/GID 10001, uses a read-only root filesystem, drops capabilities, and has a health check. `docker compose down` preserves the data volume. For external use, add a TLS-terminating reverse proxy and set `SESSION_COOKIE_SECURE=true`; do not expose this local HTTP stack directly.

## Kubernetes (single-node kind lab)

The supplied local PV is for the named kind node and is not a portable cloud-storage definition. Create a cluster, image, and Kubernetes Secret from the ignored local environment file:

```bash
kind create cluster --name healthalert
docker build --tag healthalert:local .
kind load docker-image healthalert:local --name healthalert
docker exec healthalert-control-plane mkdir -p /var/local/healthalert
kubectl apply -f kubernetes/namespace.yaml
./scripts/write_k8s_secret_env.py
kubectl -n healthalert create secret generic healthalert-secrets \
  --from-env-file=.k8s-secret.env --dry-run=client -o yaml | kubectl apply -f -
kubectl apply -f kubernetes/configmap.yaml
kubectl apply -f kubernetes/persistent-volume.yaml
kubectl apply -f kubernetes/deployment.yaml
kubectl apply -f kubernetes/service.yaml
kubectl -n healthalert rollout status deployment/healthalert
kubectl -n healthalert get deployment,pods,svc,pvc -o wide
```

The manifest uses two replicas sharing the same single-node persistent data directory; this test-cluster configuration is not high availability. Check that the PVC is `Bound` and Pods are `Ready`. Never scale this file-backed storage design across nodes.

```bash
kubectl -n healthalert scale deployment/healthalert --replicas=3
kubectl -n healthalert rollout status deployment/healthalert
kubectl -n healthalert get pods -o wide
kubectl -n healthalert get endpoints healthalert
kubectl -n healthalert scale deployment/healthalert --replicas=2
kubectl -n healthalert rollout status deployment/healthalert
kubectl -n healthalert port-forward --address 127.0.0.1 service/healthalert 8081:8000
curl -i http://127.0.0.1:8081/api/health
```

Kubernetes secrets are created from a mode-0600 ignored `.k8s-secret.env`, not committed to a ConfigMap or manifest.

## Git workflow

Use a focused feature branch and inspect the resulting history before submission:

```bash
git switch -c feature/hospital-request-workflows
# Make and test a focused change.
git add app tests README.md
git commit -m "Add hospital request workflows"
git switch main
git merge --no-ff feature/hospital-request-workflows
git log --oneline --graph --decorate --all
```

Create or select an assessor-accessible GitHub repository and include its URL in the report. Never commit `.env`, `.k8s-secret.env`, `.service.env`, runtime `instance/`, backups, or credentials.

## Limitations

- No hospital API integration, automated dispatch, ambulance GPS, clinical triage, or verified live resource feed is connected.
- Hospitals must supply resource reports through authorised staff accounts; reports can become stale and are not independently validated.
- Patient details are sensitive. Before real-world use, establish approved governance, access review, encryption/backups policy, TLS, monitoring, retention controls, and security testing.
- JSON with POSIX locking is suitable only for this small single-node deployment, not a transactional multi-node production service.
- Emergency and first-aid content is general information; call official services and follow their instructions.
