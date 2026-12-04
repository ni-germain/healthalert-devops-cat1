#!/usr/bin/env bash
set -euo pipefail

URL="${HEALTHALERT_URL:-http://127.0.0.1:5000}"
echo "Checking HealthAlert API at ${URL%/}/api/health"
curl --fail --silent --show-error --max-time 5 "${URL%/}/api/health"
printf '\n'
