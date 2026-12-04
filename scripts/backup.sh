#!/usr/bin/env bash
set -euo pipefail

if [[ "$#" -ne 2 ]]; then
    echo "Usage: $0 <data-directory> <backup-directory>" >&2
    exit 2
fi

DATA_DIR="$(realpath -e -- "$1")"
BACKUP_DIR="$2"
if [[ ! -d "$DATA_DIR" ]]; then
    echo "Error: data directory does not exist: $DATA_DIR" >&2
    exit 1
fi
mkdir -p -- "$BACKUP_DIR"
BACKUP_DIR="$(realpath -e -- "$BACKUP_DIR")"
if [[ "$DATA_DIR" == "$BACKUP_DIR" || "$BACKUP_DIR" == "$DATA_DIR/"* ]]; then
    echo "Error: backup directory must be outside the data directory." >&2
    exit 1
fi

umask 077
ARCHIVE="$BACKUP_DIR/healthalert-$(date -u +%Y%m%dT%H%M%SZ).tar.gz"
flock --shared "$DATA_DIR/.healthalert.lock" \
    tar --create --gzip --file "$ARCHIVE" --directory "$DATA_DIR" \
    -- hospitals.json emergency_contacts.json first_aid.json audit.log
printf 'Backup created: %s\n' "$ARCHIVE"
sha256sum "$ARCHIVE"
