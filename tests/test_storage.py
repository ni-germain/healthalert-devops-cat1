import json
import shutil
from concurrent.futures import ThreadPoolExecutor

from app.services.json_storage import JsonStore


def test_json_store_seeds_data_and_sets_restricted_permissions(tmp_path):
    data_dir = tmp_path / "data"
    store = JsonStore(data_dir, "app/seed_data")
    store.initialize()
    with open("app/seed_data/hospitals.json", encoding="utf-8") as seed:
        expected_facilities = len(json.load(seed))
    assert len(store.read("hospitals.json")) == expected_facilities
    assert data_dir.stat().st_mode & 0o777 == 0o750
    assert (data_dir / "audit.log").stat().st_mode & 0o777 == 0o640


def test_json_store_replaces_legacy_demo_records_and_removes_fake_metrics(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "hospitals.json").write_text(
        json.dumps([{"hospital_id": "old", "name": "DEMO - Old Facility", "is_demo": True}]),
        encoding="utf-8",
    )
    for name in ("beds.json", "medical_staff.json", "ambulances.json"):
        (data_dir / name).write_text("[]", encoding="utf-8")

    store = JsonStore(data_dir, "app/seed_data")
    store.initialize()

    hospitals = store.read("hospitals.json")
    with open("app/seed_data/hospitals.json", encoding="utf-8") as seed:
        expected_facilities = len(json.load(seed))
    assert len(hospitals) == expected_facilities
    assert all(not row.get("is_demo") for row in hospitals)
    assert all(store.read(name) == [] for name in store.LEGACY_FILES)


def test_json_store_migration_adds_seed_facilities_without_replacing_custom_records(tmp_path):
    data_dir = tmp_path / "data"
    store = JsonStore(data_dir, "app/seed_data")
    store.initialize()
    custom_record = {
        "hospital_id": "custom-facility",
        "name": "Custom Facility",
        "district": "Gasabo",
        "sector": "Remera",
    }
    store.write(
        "hospitals.json",
        [custom_record],
        actor="test",
        action="test",
        resource_id="custom-facility",
    )
    (data_dir / "data_version.json").write_text('{"version": 3}', encoding="utf-8")

    store.initialize()

    hospitals = store.read("hospitals.json")
    assert hospitals[0] == custom_record
    with open("app/seed_data/hospitals.json", encoding="utf-8") as seed:
        expected_facilities = len(json.load(seed))
    assert len(hospitals) == expected_facilities + 1
    assert json.loads((data_dir / "data_version.json").read_text())["version"] == JsonStore.DATA_VERSION


def test_json_store_appends_new_seed_facilities_on_restart_without_duplicates(tmp_path):
    seed_dir = tmp_path / "seed"
    shutil.copytree("app/seed_data", seed_dir)
    data_dir = tmp_path / "data"
    store = JsonStore(data_dir, seed_dir)
    store.initialize()
    existing = store.read("hospitals.json")
    addition = {
        "hospital_id": "new-verified-facility",
        "name": "New Verified Facility",
        "facility_type": "General Clinic",
        "district": "Gasabo",
        "sector": "Remera",
        "source_url": "https://example.org/facility",
        "source_checked_at": "2026-12-04",
    }
    seed_path = seed_dir / "hospitals.json"
    seed = json.loads(seed_path.read_text(encoding="utf-8"))
    seed.append(addition)
    seed_path.write_text(json.dumps(seed), encoding="utf-8")

    store.initialize()
    store.initialize()

    records = store.read("hospitals.json")
    assert len(records) == len(existing) + 1
    assert records[-1]["hospital_id"] == addition["hospital_id"]


def test_locked_mutations_do_not_lose_concurrent_updates(tmp_path):
    data_dir = tmp_path / "data"
    store = JsonStore(data_dir, "app/seed_data")
    store.initialize()

    def append_number(number):
        def append(records):
            records.append(number)
            return records, number

        store.mutate(
            "hospitals.json",
            append,
            actor="test",
            action="test",
            resource_id=str(number),
        )

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(append_number, range(20)))

    records = store.read("hospitals.json")
    assert {row for row in records if isinstance(row, int)} == set(range(20))
    audit = [json.loads(line) for line in (data_dir / "audit.log").read_text().splitlines()]
    assert len(audit) == 20
