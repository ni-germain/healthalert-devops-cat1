import fcntl
import json
import os
import re
import tempfile
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


class StorageError(RuntimeError):
    pass


class JsonStore:
    """Atomic JSON files with a process-shared POSIX lock and an audit log."""

    DATA_VERSION = 4
    LEGACY_FILES = ("beds.json", "medical_staff.json", "ambulances.json")

    def __init__(self, data_dir, seed_dir):
        self.data_dir = Path(data_dir).expanduser().resolve()
        self.seed_dir = Path(seed_dir).resolve()
        self.lock_path = self.data_dir / ".healthalert.lock"
        self.allowed_files = {
            "hospitals.json",
            "beds.json",
            "medical_staff.json",
            "ambulances.json",
            "accounts.json",
            "workflow.json",
            "emergency_contacts.json",
            "first_aid.json",
        }

    def initialize(self):
        self.data_dir.mkdir(mode=0o750, parents=True, exist_ok=True)
        os.chmod(self.data_dir, 0o750)
        with self._lock(exclusive=True):
            hospitals_path = self.data_dir / "hospitals.json"
            legacy_data = False
            if hospitals_path.exists():
                try:
                    with hospitals_path.open(encoding="utf-8") as source:
                        existing_hospitals = json.load(source)
                except (OSError, json.JSONDecodeError) as error:
                    raise StorageError(f"Unable to read valid hospitals.json: {error}") from error
                legacy_data = isinstance(existing_hospitals, list) and any(
                    isinstance(row, dict) and row.get("is_demo") is True
                    for row in existing_hospitals
                )
            for name in sorted(self.allowed_files):
                destination = self.data_dir / name
                source = self.seed_dir / name
                if legacy_data and name in {
                    "hospitals.json",
                    "beds.json",
                    "medical_staff.json",
                    "ambulances.json",
                    "emergency_contacts.json",
                }:
                    if not source.is_file():
                        raise StorageError(f"Required seed file is missing: {name}")
                    with source.open(encoding="utf-8") as seed:
                        self._atomic_write(name, json.load(seed))
                elif not destination.exists():
                    if not source.is_file():
                        raise StorageError(f"Required seed file is missing: {name}")
                    with source.open(encoding="utf-8") as seed:
                        self._atomic_write(name, json.load(seed))
            version_path = self.data_dir / "data_version.json"
            version = None
            if version_path.exists():
                try:
                    with version_path.open(encoding="utf-8") as source:
                        version = json.load(source)
                except (OSError, json.JSONDecodeError) as error:
                    raise StorageError(f"Unable to read valid data_version.json: {error}") from error
            if not legacy_data:
                self._merge_seed_hospitals()
            if (
                not isinstance(version, dict)
                or version.get("version", 0) < self.DATA_VERSION
                or legacy_data
            ):
                self._atomic_write("data_version.json", {"version": self.DATA_VERSION})
            audit_path = self.data_dir / "audit.log"
            audit_path.touch(mode=0o640, exist_ok=True)
            os.chmod(audit_path, 0o640)
            os.chmod(self.lock_path, 0o640)

    def _merge_seed_hospitals(self):
        seed_path = self.seed_dir / "hospitals.json"
        try:
            with seed_path.open(encoding="utf-8") as source:
                seeded = json.load(source)
            existing = self._read_unlocked("hospitals.json")
        except (OSError, json.JSONDecodeError) as error:
            raise StorageError(f"Unable to merge the hospital directory seed: {error}") from error
        if not isinstance(seeded, list) or not isinstance(existing, list):
            raise StorageError("Hospital directory data must contain JSON arrays.")

        def identity(record):
            def normalize(value):
                value = unicodedata.normalize("NFKC", value or "").casefold()
                return " ".join(re.sub(r"[^a-z0-9]+", " ", value).split())

            return tuple(
                normalize(record.get(key, ""))
                for key in ("name", "district", "sector")
            )

        merged = list(existing)
        seen_ids = {row.get("hospital_id") for row in merged if isinstance(row, dict)}
        seen_locations = {identity(row) for row in merged if isinstance(row, dict)}
        for record in seeded:
            if not isinstance(record, dict):
                raise StorageError("Every hospital directory seed entry must be an object.")
            if record.get("hospital_id") in seen_ids or identity(record) in seen_locations:
                continue
            merged.append(record)
            seen_ids.add(record.get("hospital_id"))
            seen_locations.add(identity(record))
        if len(merged) != len(existing):
            self._atomic_write("hospitals.json", merged)

    @contextmanager
    def _lock(self, exclusive):
        self.data_dir.mkdir(mode=0o750, parents=True, exist_ok=True)
        with self.lock_path.open("a", encoding="utf-8") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def _validate_name(self, name):
        if name not in self.allowed_files:
            raise StorageError("Unknown JSON data file.")

    def _atomic_write(self, name, value):
        destination = self.data_dir / name
        fd, temporary_name = tempfile.mkstemp(prefix=f".{name}.", dir=self.data_dir)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as temporary:
                json.dump(value, temporary, ensure_ascii=False, indent=2)
                temporary.write("\n")
                temporary.flush()
                os.fsync(temporary.fileno())
            os.chmod(temporary_name, 0o640)
            os.replace(temporary_name, destination)
            directory_fd = os.open(self.data_dir, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except Exception:
            try:
                os.unlink(temporary_name)
            except FileNotFoundError:
                pass
            raise

    def read(self, name):
        self._validate_name(name)
        try:
            with self._lock(exclusive=False):
                with (self.data_dir / name).open(encoding="utf-8") as source:
                    return json.load(source)
        except (OSError, json.JSONDecodeError) as error:
            raise StorageError(f"Unable to read valid {name}: {error}") from error

    def write(self, name, value, *, actor, action, resource_id):
        self._validate_name(name)
        with self._lock(exclusive=True):
            self._atomic_write(name, value)
            self._append_audit(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "actor": actor,
                    "action": action,
                    "resource": name.removesuffix(".json"),
                    "resource_id": resource_id,
                }
            )

    def mutate(self, name, mutation, *, actor, action, resource_id):
        return self.mutate_with_data(
            name,
            (),
            lambda current, _related: mutation(current),
            actor=actor,
            action=action,
            resource_id=resource_id,
        )

    def mutate_with_data(self, name, read_names, mutation, *, actor, action, resource_id):
        self._validate_name(name)
        for read_name in read_names:
            self._validate_name(read_name)
        with self._lock(exclusive=True):
            current = self._read_unlocked(name)
            related = {read_name: self._read_unlocked(read_name) for read_name in read_names}
            updated, result = mutation(current, related)
            self._atomic_write(name, updated)
            self._append_audit(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "actor": actor,
                    "action": action,
                    "resource": name.removesuffix(".json"),
                    "resource_id": resource_id,
                }
            )
            return result

    def _read_unlocked(self, name):
        try:
            with (self.data_dir / name).open(encoding="utf-8") as source:
                return json.load(source)
        except (OSError, json.JSONDecodeError) as error:
            raise StorageError(f"Unable to read valid {name}: {error}") from error

    def append_item(self, name, item, *, actor, action, resource_id):
        self._validate_name(name)
        with self._lock(exclusive=True):
            try:
                with (self.data_dir / name).open(encoding="utf-8") as source:
                    current = json.load(source)
            except (OSError, json.JSONDecodeError) as error:
                raise StorageError(f"Unable to read valid {name}: {error}") from error
            if not isinstance(current, list):
                raise StorageError(f"{name} must contain a JSON array.")
            current.append(item)
            self._atomic_write(name, current)
            self._append_audit(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "actor": actor,
                    "action": action,
                    "resource": name.removesuffix(".json"),
                    "resource_id": resource_id,
                }
            )

    def _append_audit(self, record):
        audit_path = self.data_dir / "audit.log"
        with audit_path.open("a", encoding="utf-8") as audit:
            audit.write(json.dumps(record, ensure_ascii=False) + "\n")
            audit.flush()
            os.fsync(audit.fileno())

    def audit_entries(self, limit=100):
        with self._lock(exclusive=False):
            audit_path = self.data_dir / "audit.log"
            if not audit_path.exists():
                return []
            try:
                with audit_path.open(encoding="utf-8") as audit:
                    lines = audit.readlines()[-limit:]
                return [json.loads(line) for line in reversed(lines) if line.strip()]
            except (OSError, json.JSONDecodeError) as error:
                raise StorageError(f"Unable to read audit log: {error}") from error
