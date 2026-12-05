import hashlib
import json
import os
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb


SOURCE = Path("/source")

COLLECTIONS = [
    "accounts.json",
    "hospitals.json",
    "beds.json",
    "medical_staff.json",
    "ambulances.json",
    "emergency_contacts.json",
    "first_aid.json",
    "workflow.json",
]

REQUIRED_AUDIT_FIELDS = {
    "timestamp", "actor", "action", "resource", "resource_id"
}


def load_json(path):
    with path.open(encoding="utf-8") as file:
        return json.load(file)


def main():
    database_url = os.environ["DATABASE_URL"]

    collections = {}
    hashes = {}

    for name in COLLECTIONS:
        path = SOURCE / name
        if not path.is_file():
            raise RuntimeError(f"Missing source file: {name}")

        data = load_json(path)
        if not isinstance(data, (list, dict)):
            raise RuntimeError(f"Invalid JSON structure: {name}")

        collections[name] = data
        hashes[name] = hashlib.sha256(
            json.dumps(
                data, sort_keys=True, ensure_ascii=False,
                separators=(",", ":")
            ).encode("utf-8")
        ).hexdigest()

    version_data = load_json(SOURCE / "data_version.json")
    if not isinstance(version_data, dict) or "version" not in version_data:
        raise RuntimeError("Invalid data_version.json")

    audit_path = SOURCE / "audit.log"
    audit_records = []

    with audit_path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            if not line.strip():
                continue

            record = json.loads(line)

            if not isinstance(record, dict):
                raise RuntimeError(
                    f"Invalid audit record on line {line_number}"
                )

            if not REQUIRED_AUDIT_FIELDS.issubset(record):
                raise RuntimeError(
                    f"Missing audit fields on line {line_number}"
                )

            audit_records.append(record)

    if len(audit_records) != 61:
        raise RuntimeError(
            f"Expected 61 audit records; found {len(audit_records)}"
        )

    audit_hash = hashlib.sha256(audit_path.read_bytes()).hexdigest()

    with psycopg.connect(database_url) as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT pg_advisory_xact_lock(26012026)
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS healthalert_documents (
                    name TEXT PRIMARY KEY,
                    data JSONB NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS healthalert_audit (
                    id BIGSERIAL PRIMARY KEY,
                    record JSONB NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS healthalert_metadata (
                    name TEXT PRIMARY KEY,
                    data JSONB NOT NULL
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS healthalert_migrations (
                    name TEXT PRIMARY KEY,
                    details JSONB NOT NULL,
                    completed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)

            cursor.execute("""
                SELECT details
                FROM healthalert_migrations
                WHERE name = 'json_to_postgresql_v1'
            """)

            if cursor.fetchone():
                print("Migration marker already exists.")
                print("No data was imported or changed.")
                return

            cursor.execute("""
                SELECT
                    (SELECT COUNT(*) FROM healthalert_documents),
                    (SELECT COUNT(*) FROM healthalert_audit),
                    (SELECT COUNT(*) FROM healthalert_metadata)
            """)

            existing = cursor.fetchone()

            if any(existing):
                raise RuntimeError(
                    "PostgreSQL contains existing data. "
                    "Migration stopped to prevent overwriting it."
                )

            for name, data in collections.items():
                cursor.execute("""
                    INSERT INTO healthalert_documents (name, data)
                    VALUES (%s, %s)
                """, (name, Jsonb(data)))

            for record in audit_records:
                cursor.execute("""
                    INSERT INTO healthalert_audit (record)
                    VALUES (%s)
                """, (Jsonb(record),))

            cursor.execute("""
                INSERT INTO healthalert_metadata (name, data)
                VALUES ('data_version', %s)
            """, (Jsonb(version_data),))

            details = {
                "source": "original JSON data volume",
                "data_version": version_data["version"],
                "collection_counts": {
                    name: len(data) for name, data in collections.items()
                },
                "collection_sha256": hashes,
                "audit_count": len(audit_records),
                "audit_sha256": audit_hash,
            }

            cursor.execute("""
                INSERT INTO healthalert_migrations (name, details)
                VALUES ('json_to_postgresql_v1', %s)
            """, (Jsonb(details),))

            # Verify every collection before the transaction commits.
            for name, original in collections.items():
                cursor.execute("""
                    SELECT data
                    FROM healthalert_documents
                    WHERE name = %s
                """, (name,))

                imported = cursor.fetchone()[0]

                if imported != original:
                    raise RuntimeError(
                        f"Content verification failed: {name}"
                    )

            cursor.execute("""
                SELECT COUNT(*)
                FROM healthalert_audit
            """)

            imported_audit_count = cursor.fetchone()[0]

            if imported_audit_count != len(audit_records):
                raise RuntimeError("Audit count verification failed")

            # Verify every audit record and its original insertion order.
            cursor.execute("""
                SELECT record
                FROM healthalert_audit
                ORDER BY id ASC
            """)

            imported_audit_records = [
                row[0] for row in cursor.fetchall()
            ]

            if imported_audit_records != audit_records:
                raise RuntimeError(
                    "Audit content or ordering verification failed"
                )

            cursor.execute("""
                SELECT data
                FROM healthalert_metadata
                WHERE name = 'data_version'
            """)

            if cursor.fetchone()[0] != version_data:
                raise RuntimeError("Data version verification failed")

    print("Migration completed successfully.")
    print("Data version:", version_data["version"])

    for name, data in collections.items():
        print(f"{name}: {len(data) if isinstance(data, list) else 'dictionary'} verified")

    print("Audit records:", len(audit_records), "verified")
    print("All collection contents verified.")
    print("Migration marker recorded.")


if __name__ == "__main__":
    main()
