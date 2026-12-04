#!/usr/bin/env bash
set -euo pipefail

if [[ "$EUID" -ne 0 ]]; then
    echo "Run with sudo: $0" >&2
    exit 1
fi
if [[ ! -f .env || ! -f requirements.txt || ! -f run.py ]]; then
    echo "Run this script from the HealthAlert project root with a configured .env." >&2
    exit 1
fi
if ! grep -Eq '^SECRET_KEY=.+$' .env; then
    echo "Configure SECRET_KEY in .env first." >&2
    exit 1
fi
if ! grep -Eq '^ADMIN_EMAIL=.+$' .env && ! grep -Eq '^ADMIN_USERNAME=.+$' .env; then
    echo "Configure ADMIN_EMAIL or ADMIN_USERNAME in .env first." >&2
    exit 1
fi
if ! grep -Eq '^ADMIN_INITIAL_PASSWORD=.+$' .env && {
    ! grep -Eq '^ADMIN_USERNAME=.+$' .env ||
    ! grep -Eq '^ADMIN_PASSWORD_HASH=.+$' .env
}; then
    echo "Configure ADMIN_INITIAL_PASSWORD or both legacy administrator variables in .env." >&2
    exit 1
fi
if ! systemctl is-system-running >/dev/null 2>&1; then
    echo "systemd is not available in this environment." >&2
    exit 1
fi

ROOT="$(pwd -P)"
bash "$ROOT/scripts/provision_linux.sh"
install -d --owner=root --group=healthalert --mode=0750 /opt/healthalert
tar --create --file=- \
    --exclude='./.git' --exclude='./.venv' --exclude='./.env' \
    --exclude='./.k8s-secret.env' --exclude='./instance' --exclude='./backups' . \
    | tar --extract --file=- --directory=/opt/healthalert
chown -R root:healthalert /opt/healthalert
find /opt/healthalert -type d -exec chmod 0750 {} +
find /opt/healthalert -type f -exec chmod 0640 {} +
python3 -m venv --clear /opt/healthalert/.venv
/opt/healthalert/.venv/bin/pip install --disable-pip-version-check -r /opt/healthalert/requirements.txt
install -d --owner=root --group=healthalert --mode=0750 /etc/healthalert
python3 "$ROOT/scripts/write_service_env.py"
install -o root -g healthalert -m 0640 "$ROOT/.service.env" /etc/healthalert/healthalert.env
rm -- "$ROOT/.service.env"
install -o root -g root -m 0644 /opt/healthalert/deploy/healthalert.service /etc/systemd/system/healthalert.service
systemctl daemon-reload
systemctl enable --now healthalert.service
systemctl --no-pager --full status healthalert.service
