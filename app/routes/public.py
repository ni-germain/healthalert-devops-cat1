from flask import Blueprint, current_app, jsonify, request

from app.errors import ApiError
from app.services.resources import is_hospital_facility
from app.services.request_workflow import (
    effective_ambulance_record,
    effective_bed_record,
    _future_datetime,
)
from app.services.workflow_state import expire_reservations


public_api = Blueprint("public_api", __name__, url_prefix="/api")
DIRECTORY_SOURCE = "https://www.moh.gov.rw/affiliates-teaching-hospitals/hospitals"


def _store():
    return current_app.extensions["healthalert_store"]


def _resource_record(filename, hospital_id, hospital_name):
    record = next(
        (row for row in _store().read(filename) if row["hospital_id"] == hospital_id),
        None,
    )
    if record is None or not record.get("last_updated"):
        return {
            "hospital_id": hospital_id,
            "hospital_name": hospital_name,
            "report_status": "not_reported",
            "last_updated": None,
            "updated_by": None,
        }
    private_fields = {
        "reports",
        "verified_by",
        "verified_at",
        "verification_note",
        "published_by",
    }
    public_record = {
        key: value for key, value in record.items() if key not in private_fields
    }
    return {
        **public_record,
        "hospital_name": hospital_name,
        "report_status": "reported",
    }


def _hospital_resources(hospital):
    hospital_id = hospital["hospital_id"]
    name = hospital["name"]
    workflow = _store().read("workflow.json")
    beds = _resource_record("beds.json", hospital_id, name)
    ambulances = _resource_record("ambulances.json", hospital_id, name)
    if beds["report_status"] == "reported":
        beds = effective_bed_record(beds, workflow)
    if ambulances["report_status"] == "reported":
        ambulances = effective_ambulance_record(ambulances, workflow)
    return {
        "beds": beds,
        "medical_staff": _resource_record("medical_staff.json", hospital_id, name),
        "ambulances": ambulances,
    }


@public_api.get("/health")
def health():
    hospitals = _store().read("hospitals.json")
    return jsonify(
        status="ok",
        service="HealthAlert",
        hospitals_loaded=sum(is_hospital_facility(row) for row in hospitals),
        facilities_loaded=len(hospitals),
        source_url=DIRECTORY_SOURCE,
        source_checked_at=max((row["source_checked_at"] for row in hospitals), default=None),
    )


@public_api.get("/summary")
def summary():
    hospitals = _store().read("hospitals.json")
    district_counts = {
        district: sum(row.get("district") == district for row in hospitals)
        for district in ("Gasabo", "Kicukiro", "Nyarugenge")
    }
    return jsonify(
        hospitals=sum(is_hospital_facility(row) for row in hospitals),
        facilities=len(hospitals),
        districts=len({row["district"] for row in hospitals}),
        facility_types=len({row["facility_type"] for row in hospitals}),
        district_counts=district_counts,
        beds_reported=len(_store().read("beds.json")),
        staff_reports=len(_store().read("medical_staff.json")),
        ambulance_reports=len(_store().read("ambulances.json")),
        source_checked_at=max((row["source_checked_at"] for row in hospitals), default=None),
    )


@public_api.get("/hospitals")
def hospitals():
    records = _store().read("hospitals.json")
    district = request.args.get("district", "").strip().casefold()
    query = request.args.get("q", "").strip().casefold()
    facility_type = request.args.get("type", "").strip().casefold()
    service_filter = request.args.get("service", "").strip().casefold()
    searchable_fields = ("name", "facility_type", "district", "sector", "cell")
    records = [
        row
        for row in records
        if (not district or row["district"].casefold() == district)
        and (not facility_type or row["facility_type"].casefold() == facility_type)
        and (
            not service_filter
            or any(service_filter == item.casefold() for item in row.get("services", []))
        )
        and (
            not query
            or any(query in str(row.get(field, "")).casefold() for field in searchable_fields)
            or any(query in service.casefold() for service in row.get("services", []))
        )
    ]
    records.sort(key=lambda row: (row["name"].casefold(), row["hospital_id"]))
    return jsonify(items=records, count=len(records))


@public_api.get("/hospitals/<hospital_id>")
def hospital_detail(hospital_id):
    expire_reservations(_store())
    hospital = next((row for row in _store().read("hospitals.json") if row["hospital_id"] == hospital_id), None)
    if not hospital:
        raise ApiError(404, "hospital_not_found", "No hospital record matches that ID.")
    return jsonify(hospital=hospital, resources=_hospital_resources(hospital))


@public_api.get("/beds")
def beds():
    expire_reservations(_store())
    hospitals = _store().read("hospitals.json")
    workflow = _store().read("workflow.json")
    items = []
    for hospital in filter(is_hospital_facility, hospitals):
        record = _resource_record("beds.json", hospital["hospital_id"], hospital["name"])
        if record["report_status"] == "reported":
            record = effective_bed_record(record, workflow)
        else:
            record["available_beds"] = None
        items.append(record)
    return jsonify(items=items, count=len(items))


@public_api.get("/medical-staff")
def medical_staff():
    hospitals = _store().read("hospitals.json")
    return jsonify(
        items=[
            _hospital_resources(hospital)["medical_staff"]
            for hospital in hospitals
            if is_hospital_facility(hospital)
        ],
        count=sum(is_hospital_facility(row) for row in hospitals),
    )


@public_api.get("/ambulances")
def ambulances():
    expire_reservations(_store())
    hospitals = _store().read("hospitals.json")
    workflow = _store().read("workflow.json")
    items = []
    for hospital in filter(is_hospital_facility, hospitals):
        record = _resource_record("ambulances.json", hospital["hospital_id"], hospital["name"])
        if record["report_status"] == "reported":
            record = effective_ambulance_record(record, workflow)
        items.append(record)
    return jsonify(
        items=items,
        count=len(items),
    )


@public_api.get("/appointments/availability")
def appointment_availability():
    hospital_id = request.args.get("hospital_id", "")
    department = request.args.get("department", "").strip()
    preferred_date = request.args.get("date", "")
    preferred_time = request.args.get("time", "")
    hospital = next(
        (row for row in _store().read("hospitals.json") if row["hospital_id"] == hospital_id),
        None,
    )
    if hospital is None or not department or len(department) > 100:
        raise ApiError(400, "invalid_appointment_query", "Choose a registered hospital and department.")
    preferred_at = _future_datetime(preferred_date, preferred_time)
    state = _store().read("workflow.json")
    capacity = next(
        (
            row["capacity"]
            for row in state["appointment_capacities"]
            if row["hospital_id"] == hospital_id
            and row["department"].casefold() == department.casefold()
        ),
        None,
    )
    if capacity is None:
        return jsonify(
            configured=False,
            hospital_name=hospital["name"],
            department=department,
            date=preferred_date,
            time=preferred_time,
            available=None,
            message="Appointment capacity has not been configured by this hospital.",
        )
    booked = sum(
        row["type"] == "appointments"
        and row["hospital_id"] == hospital_id
        and row["department"].casefold() == department.casefold()
        and row["preferred_at"] == preferred_at
        and row["status"] in {"Approved", "In Progress"}
        for row in state["requests"]
    )
    return jsonify(
        configured=True,
        hospital_name=hospital["name"],
        department=department,
        date=preferred_date,
        time=preferred_time,
        capacity=capacity,
        booked=booked,
        available=max(0, capacity - booked),
    )


@public_api.get("/emergency-contacts")
def emergency_contacts():
    return jsonify(items=_store().read("emergency_contacts.json"))


@public_api.get("/first-aid")
def first_aid():
    return jsonify(items=_store().read("first_aid.json"))
