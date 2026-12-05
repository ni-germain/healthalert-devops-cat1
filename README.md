# HealthAlert

HealthAlert is a healthcare facility directory and hospital-managed service-request platform for Kigali, Rwanda. It allows patients to find healthcare facilities and submit requests for beds, ambulance assistance, and appointments. Authorised hospital staff manage requests and report available resources.

**Student:** NIYONKURU Germain  
**Registration Number:** 26RP00363  
**Project:** CAT1 – DevOps Project

## Project Links

- **GitHub:** https://github.com/ni-germain/healthalert-devops-cat1
- **Docker Hub:** https://hub.docker.com/r/nigermain/26rp00363
- **Docker Image:** `nigermain/26rp00363:latest`

## Main Features

- Healthcare facility directory containing 110 Kigali facility records.
- Hospital search and filtering by district, facility type, and services.
- Bed, ambulance, medical staff, and appointment resource reporting.
- Patient bed, ambulance, and appointment requests.
- Request tracking using a reference number and phone verification.
- Hospital staff dashboard for managing requests.
- Super Administrator dashboard for managing facilities, accounts, resources, and reports.
- Resource verification and publication workflow.
- Audit logging and in-app notifications.
- Optional Gmail SMTP and HTTPS SMS notification support.
- Role-based access control and password hashing.
- Docker containerisation and Kubernetes deployment.
- PostgreSQL database integration and JSON data migration.

## Technology Stack

| Area | Technologies |
|---|---|
| Backend | Python, Flask |
| Frontend | HTML, CSS, JavaScript |
| Database | PostgreSQL, JSON storage |
| Web server | Gunicorn, Nginx |
| Version control | Git, GitHub |
| Containerisation | Docker, Docker Compose |
| Orchestration | Kubernetes, kind |
| Operating system | Linux / Ubuntu |
| Notifications | Gmail SMTP, HTTPS SMS |

## Application Architecture

The application follows a client-server architecture.

1. Patients and hospital staff access the responsive web interface.
2. Nginx handles incoming web requests.
3. Flask provides application routes and REST APIs.
4. Authentication and role-based access control protect restricted operations.
5. Application data is stored using the configured persistence layer.
6. Optional notification services support email and SMS delivery.

The Kubernetes deployment uses PostgreSQL with persistent storage. Existing JSON application data was migrated using a Kubernetes Job.

## Requirements

For local development:

- Ubuntu/Linux
- Python 3.10 or later
- Git
- Python virtual environment

For containerisation:

- Docker Engine or Docker Desktop
- Docker Compose v2

For Kubernetes:

- kubectl
- kind

## Installation

Clone the repository:

```bash
git clone https://github.com/ni-germain/healthalert-devops-cat1.git
cd healthalert-devops-cat1
```

Prepare the application:

```bash
chmod +x scripts/*.sh
./scripts/setup.sh
```

Set the initial administrator password:

```bash
.venv/bin/python scripts/set_admin_password.py
```

Start the application:

```bash
set -a
source .env
set +a

.venv/bin/python run.py
```

Open the application:

```text
http://127.0.0.1:5000
```

## Application Routes

| Route | Description |
|---|---|
| `/` | Home page |
| `/hospitals` | Healthcare facility directory |
| `/resources` | Resource availability |
| `/requests` | Patient service requests |
| `/track` | Request tracking |
| `/emergency` | Emergency contacts |
| `/first-aid` | First-aid information |
| `/admin` | Super Administrator portal |
| `/hospital` | Hospital staff portal |

## API Overview

| Endpoint | Description |
|---|---|
| `GET /api/health` | Application health |
| `GET /api/summary` | Facility and resource summary |
| `GET /api/hospitals` | Search facilities |
| `GET /api/hospitals/<hospital_id>` | Facility details |
| `GET /api/beds` | Bed availability |
| `GET /api/ambulances` | Ambulance information |
| `GET /api/medical-staff` | Medical staff information |
| `POST /api/requests/beds` | Submit a bed request |
| `POST /api/requests/ambulances` | Submit an ambulance request |
| `POST /api/requests/appointments` | Submit an appointment request |
| `GET /api/requests/<reference_number>` | Track a request |
| `POST /api/auth/login` | User authentication |
| `POST /api/auth/logout` | User logout |

State-changing browser requests require CSRF protection. Hospital accounts are restricted to their assigned facilities.

## Docker Deployment

Start the application using Docker Compose:

```bash
docker compose up --build --detach
```

Check the running services:

```bash
docker compose ps
```

Check application health:

```bash
curl http://127.0.0.1:8080/api/health
```

View logs:

```bash
docker compose logs --tail=50 app nginx
```

Stop the services without deleting persistent volumes:

```bash
docker compose down
```

## Docker Hub

The published Docker image is:

```text
nigermain/26rp00363:latest
```

Pull the image:

```bash
docker pull nigermain/26rp00363:latest
```

Docker Hub repository:

https://hub.docker.com/r/nigermain/26rp00363

## Kubernetes Deployment

HealthAlert was deployed to a local Kubernetes cluster using kind.

Create the cluster:

```bash
kind create cluster --name healthalert
```

Create the namespace:

```bash
kubectl apply -f kubernetes/namespace.yaml
```

Deploy PostgreSQL storage and services:

```bash
kubectl apply -f kubernetes/postgres-storage.yaml
kubectl apply -f kubernetes/postgres.yaml
```

Deploy the application:

```bash
kubectl apply -f kubernetes/configmap.yaml
kubectl apply -f kubernetes/deployment.yaml
kubectl apply -f kubernetes/service.yaml
```

Verify the deployment:

```bash
kubectl get pods,services,pvc -n healthalert
```

Check application rollout:

```bash
kubectl rollout status deployment/healthalert -n healthalert
```

The existing JSON data was migrated to PostgreSQL using:

```bash
kubectl apply -f kubernetes/migrate-to-postgres.yaml
```

Check migration status:

```bash
kubectl get jobs -n healthalert
```

The final application deployment was verified with two ready replicas. PostgreSQL persistent storage was also verified.

## Testing

Run the automated tests:

```bash
.venv/bin/python -m pytest -q
```

Final test result:

```text
45 passed, 1 warning in 9.27s
```

Additional verification included:

- Linux service and file permissions.
- Application health endpoints.
- GitHub repository and branch publication.
- Docker image build and publication.
- Docker Compose service health.
- Kubernetes deployment and scaling.
- PostgreSQL deployment and persistent storage.
- JSON-to-PostgreSQL migration.
- Gmail SMTP connection and authentication.

SMTP authentication was tested successfully. However, no actual patient email was sent, so inbox delivery remains unverified.

## Security

HealthAlert implements:

- Password hashing.
- Role-based access control.
- CSRF protection.
- Signed sessions.
- Restricted hospital account access.
- Request reference and phone verification.
- Audit logging.
- Environment-based configuration.
- Persistent data storage.

Sensitive configuration files such as `.env` and Kubernetes secret environment files must never be committed to GitHub.

## Data Sources

The facility directory uses publicly available healthcare provider information from:

- Rwanda Ministry of Health: https://www.moh.gov.rw/
- Rwanda Military Medical Insurance provider directory.

The facility snapshot contains 110 Kigali entries and was checked on 4 December 2026. Directory information is not a live hospital information-system feed.

Emergency and first-aid information is provided with source attribution.

## Project Limitations

- No direct hospital information-system integration.
- No automated ambulance dispatch.
- No live ambulance GPS tracking.
- No clinical diagnosis or automated triage.
- Resource availability depends on authorised hospital reports.
- Production deployment requires additional security, privacy, monitoring, backup, and high-availability controls.

## Git Workflow

The published repository includes:

- `main`
- `feature/gmail-resource-management`

Latest deployment commit:

```text
16071c0 Deploy HealthAlert with PostgreSQL on Kubernetes
```

Inspect project history:

```bash
git log --oneline --graph --decorate --all
```

## Conclusion

HealthAlert demonstrates the development and deployment of a healthcare service platform using modern DevOps practices. The project integrates Linux administration, networking, Git version control, Docker, Docker Compose, Kubernetes, PostgreSQL, automated testing, and deployment verification.
