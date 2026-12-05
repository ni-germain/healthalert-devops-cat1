import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from app.services.json_storage import StorageError


class PostgresStore:
    """PostgreSQL JSONB storage with transactional updates and audit logging."""

    DATA_VERSION = 4

    ALLOWED_FILES = {
        "hospitals.json",
        "beds.json",
        "medical_staff.json",
        "ambulances.json",
        "accounts.json",
        "workflow.json",
        "emergency_contacts.json",
        "first_aid.json",
    }

    def __init__(self, database_url, seed_dir):
        self.database_url = database_url
        self.seed_dir = Path(seed_dir).resolve()

    def _connect(self):
        return psycopg.connect(self.database_url)

    def _validate_name(self, name):
        if name not in self.ALLOWED_FILES:
            raise StorageError("Unknown JSON data file.")

    def _audit(self, cursor, name, actor, action, resource_id):
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "actor": actor,
            "action": action,
            "resource": name.removesuffix(".json"),
            "resource_id": resource_id,
        }
        cursor.execute(
            """
            INSERT INTO healthalert_audit (record)
            VALUES (%s)
            """,
            (Jsonb(record),),
        )

    def initialize(self):
        try:
            with self._connect() as connection:
                with connection.cursor() as cursor:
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

                    # Insert seed data only when a collection is missing.
                    for name in sorted(self.ALLOWED_FILES):
                        seed_path = self.seed_dir / name

                        if not seed_path.is_file():
                            raise StorageError(
                                f"Required seed file is missing: {name}"
                            )

                        with seed_path.open(encoding="utf-8") as source:
                            seed_data = json.load(source)

                        cursor.execute(
                            """
                            INSERT INTO healthalert_documents (name, data)
                            VALUES (%s, %s)
                            ON CONFLICT (name) DO NOTHING
                            """,
                            (name, Jsonb(seed_data)),
                        )

                    cursor.execute("""
                        INSERT INTO healthalert_metadata (name, data)
                        VALUES ('data_version', %s)
                        ON CONFLICT (name) DO NOTHING
                    """, (Jsonb({"version": self.DATA_VERSION}),))

                    # Preserve the existing JSON storage's hospital seed merge.
                    cursor.execute("""
                        SELECT data
                        FROM healthalert_documents
                        WHERE name = 'hospitals.json'
                        FOR UPDATE
                    """)
                    existing = cursor.fetchone()[0]

                    with (self.seed_dir / "hospitals.json").open(
                        encoding="utf-8"
                    ) as source:
                        seeded = json.load(source)

                    if not isinstance(existing, list) or not isinstance(seeded, list):
                        raise StorageError(
                            "Hospital directory data must contain JSON arrays."
                        )

                    def identity(record):
                        def normalize(value):
                            value = unicodedata.normalize(
                                "NFKC", value or ""
                            ).casefold()
                            return " ".join(
                                re.sub(r"[^a-z0-9]+", " ", value).split()
                            )

                        return tuple(
                            normalize(record.get(key, ""))
                            for key in ("name", "district", "sector")
                        )

                    merged = list(existing)
                    seen_ids = {
                        row.get("hospital_id")
                        for row in merged
                        if isinstance(row, dict)
                    }
                    seen_locations = {
                        identity(row)
                        for row in merged
                        if isinstance(row, dict)
                    }

                    for record in seeded:
                        if not isinstance(record, dict):
                            raise StorageError(
                                "Every hospital seed entry must be an object."
                            )

                        if (
                            record.get("hospital_id") in seen_ids
                            or identity(record) in seen_locations
                        ):
                            continue

                        merged.append(record)
                        seen_ids.add(record.get("hospital_id"))
                        seen_locations.add(identity(record))

                    if len(merged) != len(existing):
                        cursor.execute(
                            """
                            UPDATE healthalert_documents
                            SET data = %s, updated_at = NOW()
                            WHERE name = 'hospitals.json'
                            """,
                            (Jsonb(merged),),
                        )

        except psycopg.Error as error:
            raise StorageError(
                "Unable to initialize PostgreSQL storage."
            ) from error

    def read(self, name):
        self._validate_name(name)

        try:
            with self._connect() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT data
                        FROM healthalert_documents
                        WHERE name = %s
                        """,
                        (name,),
                    )
                    row = cursor.fetchone()

                    if row is None:
                        raise StorageError(f"Data collection not found: {name}")

                    return row[0]

        except psycopg.Error as error:
            raise StorageError(f"Unable to read {name}.") from error

    def write(self, name, value, *, actor, action, resource_id):
        self._validate_name(name)

        try:
            with self._connect() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO healthalert_documents (name, data)
                        VALUES (%s, %s)
                        ON CONFLICT (name)
                        DO UPDATE SET
                            data = EXCLUDED.data,
                            updated_at = NOW()
                        """,
                        (name, Jsonb(value)),
                    )
                    self._audit(cursor, name, actor, action, resource_id)

        except psycopg.Error as error:
            raise StorageError(f"Unable to write {name}.") from error

    def mutate(self, name, mutation, *, actor, action, resource_id):
        return self.mutate_with_data(
            name,
            (),
            lambda current, _related: mutation(current),
            actor=actor,
            action=action,
            resource_id=resource_id,
        )

    def mutate_with_data(
        self, name, read_names, mutation, *, actor, action, resource_id
    ):
        self._validate_name(name)

        for read_name in read_names:
            self._validate_name(read_name)

        names = sorted(set([name, *read_names]))

        try:
            with self._connect() as connection:
                with connection.cursor() as cursor:
                    # Lock collections in a consistent order to prevent
                    # concurrent updates from overwriting one another.
                    current_data = {}

                    for collection in names:
                        cursor.execute(
                            """
                            SELECT data
                            FROM healthalert_documents
                            WHERE name = %s
                            FOR UPDATE
                            """,
                            (collection,),
                        )
                        row = cursor.fetchone()

                        if row is None:
                            raise StorageError(
                                f"Data collection not found: {collection}"
                            )

                        current_data[collection] = row[0]

                    related = {
                        read_name: current_data[read_name]
                        for read_name in read_names
                    }

                    updated, result = mutation(current_data[name], related)

                    cursor.execute(
                        """
                        UPDATE healthalert_documents
                        SET data = %s, updated_at = NOW()
                        WHERE name = %s
                        """,
                        (Jsonb(updated), name),
                    )

                    self._audit(cursor, name, actor, action, resource_id)

                    return result

        except psycopg.Error as error:
            raise StorageError(
                f"Unable to update {name} in PostgreSQL."
            ) from error

    def append_item(self, name, item, *, actor, action, resource_id):
        def append(current):
            if not isinstance(current, list):
                raise StorageError(f"{name} must contain a JSON array.")

            current.append(item)
            return current, None

        return self.mutate(
            name,
            append,
            actor=actor,
            action=action,
            resource_id=resource_id,
        )

    def audit_entries(self, limit=100):
        try:
            with self._connect() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT record
                        FROM healthalert_audit
                        ORDER BY id DESC
                        LIMIT %s
                        """,
                        (max(0, int(limit)),),
                    )
                    return [row[0] for row in cursor.fetchall()]

        except (psycopg.Error, ValueError, TypeError) as error:
            raise StorageError(
                "Unable to retrieve audit records."
            ) from error
