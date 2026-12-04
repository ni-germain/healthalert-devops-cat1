#!/usr/bin/env bash
set -euo pipefail

if [[ "$EUID" -ne 0 ]]; then
    echo "Run with sudo: $0" >&2
    exit 1
fi

groupadd --system --force healthalert
if ! id healthalert >/dev/null 2>&1; then
    useradd --system --gid healthalert --home-dir /var/lib/healthalert \
        --create-home --shell /usr/sbin/nologin healthalert
fi
install -d --owner=healthalert --group=healthalert --mode=0750 /var/lib/healthalert/data

printf 'Provisioned restricted account and data directory:\\n'
id healthalert
stat -c '%A %U:%G %n' /var/lib/healthalert /var/lib/healthalert/data
