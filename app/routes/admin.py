from flask import Blueprint, current_app, jsonify, request

from app.errors import ApiError
from app.services.authentication import (
    admin_required,
    csrf_protected,
    current_account,
    require_json_object,
)
from app.services.resources import (
    normalize_ambulance_update,
    normalize_bed_update,
    normalize_emergency_contact,
    normalize_first_aid,
    normalize_hospital,
    hospital_identity,
    normalize_staff_update,
)
from app.services.request_workflow import effective_ambulance_record, effective_bed_record


admin_api = Blueprint("admin_api", __name__, url_prefix="/api/admin")


def _store():
    return current_app.extensions["healthalert_store"]


def _actor():
    return current_account()["email"]


def _update_hospital_resource(filename, hospital_id, payload, normalize, result_key):
    hospital = next(
        (row for row in _store().read("hospitals.json") if row["hospital_id"] == hospital_id),
        None,
    )
    if not hospital:
        raise ApiError(404, "hospital_not_found", "No hospital record matches that ID.")
    record = normalize(payload, hospital_id, _actor())

    def update(records, related):
        state = related["workflow.json"]
        if filename == "beds.json":
            effective = effective_bed_record(record, state)
            if min(
                effective["available_beds"],
                effective["general_available"],
                effective["icu_available"],
                effective["emergency_available"],
            ) < 0:
                raise ApiError(409, "resource_in_use", "The report cannot reduce capacity below current reservations or occupancy.")
        elif filename == "ambulances.json":
            effective = effective_ambulance_record(record, state)
            if effective["available"] < 0:
                raise ApiError(409, "resource_in_use", "The report cannot reduce ambulance availability below active assignments.")
        index = next((i for i, row in enumerate(records) if row["hospital_id"] == hospital_id), None)
        if index is None:
            records.append(record)
        else:
            records[index] = record
        return records, record

    record = _store().mutate_with_data(
        filename,
        ("workflow.json",),
        update,
        actor=_actor(),
        action="update",
        resource_id=hospital_id,
    )
    return jsonify(**{result_key: record})


@admin_api.get("/audit")
@admin_required
def audit():
    return jsonify(items=_store().audit_entries())


@admin_api.get("/resource-reports")
@admin_required
def resource_reports():
    hospitals = _store().read("hospitals.json")
    bed_records = _store().read("beds.json")
    staff_records = _store().read("medical_staff.json")
    ambulance_records = _store().read("ambulances.json")
    items = []
    for hospital in hospitals:
        hospital_id = hospital["hospital_id"]
        row = {"hospital_id": hospital_id, "hospital_name": hospital["name"]}
        for key, records in (
            ("beds", bed_records),
            ("medical_staff", staff_records),
            ("ambulances", ambulance_records),
        ):
            record = next(
                (item for item in records if item["hospital_id"] == hospital_id),
                None,
            )
            row[key] = {**record, "report_status": "reported"} if record else {
                "hospital_id": hospital_id,
                "report_status": "not_reported",
            }
        items.append(row)
    return jsonify(items=items)


@admin_api.post("/hospitals")
@admin_required
@csrf_protected
def create_hospital():
    payload = require_json_object()
    hospital = normalize_hospital(payload, actor=_actor())
    if any(
        hospital_identity(record) == hospital_identity(hospital)
        for record in _store().read("hospitals.json")
    ):
        raise ApiError(
            409,
            "duplicate_facility",
            "A facility with the same name and administrative location is already listed.",
        )
    _store().append_item(
        "hospitals.json",
        hospital,
        actor=_actor(),
        action="create",
        resource_id=hospital["hospital_id"],
    )
    return jsonify(hospital=hospital), 201


@admin_api.put("/hospitals/<hospital_id>")
@admin_required
@csrf_protected
def update_hospital(hospital_id):
    payload = require_json_object()
    actor = _actor()
    if "hospital_id" in payload and payload["hospital_id"] != hospital_id:
        raise ApiError(400, "immutable_id", "hospital_id cannot be changed.")

    def update(records):
        index = next((i for i, row in enumerate(records) if row["hospital_id"] == hospital_id), None)
        if index is None:
            raise ApiError(404, "hospital_not_found", "No hospital record matches that ID.")
        hospital = normalize_hospital(payload, existing=records[index], actor=actor)
        hospital["hospital_id"] = hospital_id
        records[index] = hospital
        return records, hospital

    hospital = _store().mutate(
        "hospitals.json", update, actor=actor, action="update", resource_id=hospital_id
    )
    return jsonify(hospital=hospital)


@admin_api.put("/beds/<hospital_id>")
@admin_required
@csrf_protected
def update_beds(hospital_id):
    return _update_hospital_resource(
        "beds.json", hospital_id, require_json_object(), normalize_bed_update, "beds"
    )


@admin_api.put("/medical-staff/<hospital_id>")
@admin_required
@csrf_protected
def update_staff(hospital_id):
    return _update_hospital_resource(
        "medical_staff.json", hospital_id, require_json_object(), normalize_staff_update, "medical_staff"
    )


@admin_api.put("/ambulances/<hospital_id>")
@admin_required
@csrf_protected
def update_ambulances(hospital_id):
    return _update_hospital_resource(
        "ambulances.json", hospital_id, require_json_object(), normalize_ambulance_update, "ambulances"
    )


@admin_api.post("/emergency-contacts")
@admin_required
@csrf_protected
def create_emergency_contact():
    contact = normalize_emergency_contact(require_json_object())
    if any(row["contact_id"] == contact["contact_id"] for row in _store().read("emergency_contacts.json")):
        raise ApiError(409, "duplicate_contact", "That emergency contact ID is already in use.")
    _store().append_item(
        "emergency_contacts.json",
        contact,
        actor=_actor(),
        action="create",
        resource_id=contact["contact_id"],
    )
    return jsonify(contact=contact), 201


@admin_api.put("/emergency-contacts/<contact_id>")
@admin_required
@csrf_protected
def update_emergency_contact(contact_id):
    payload = require_json_object()

    def update(records):
        index = next((i for i, row in enumerate(records) if row["contact_id"] == contact_id), None)
        if index is None:
            raise ApiError(404, "contact_not_found", "No emergency contact matches that ID.")
        contact = normalize_emergency_contact({**records[index], **payload, "contact_id": contact_id})
        records[index] = contact
        return records, contact

    contact = _store().mutate(
        "emergency_contacts.json", update, actor=_actor(), action="update", resource_id=contact_id
    )
    return jsonify(contact=contact)


@admin_api.put("/first-aid/<article_id>")
@admin_required
@csrf_protected
def update_first_aid(article_id):
    payload = require_json_object()

    def update(records):
        index = next((i for i, row in enumerate(records) if row["id"] == article_id), None)
        if index is None:
            raise ApiError(404, "article_not_found", "No first-aid article matches that ID.")
        article = normalize_first_aid(payload, existing=records[index])
        if article["source_url"] and not any(
            article["source_url"] == row.get("source_url") for row in records
        ):
            raise ApiError(400, "source_not_approved", "First-aid source URLs must match an approved source already in the data set.")
        records[index] = article
        return records, article

    article = _store().mutate(
        "first_aid.json", update, actor=_actor(), action="update", resource_id=article_id
    )
    return jsonify(article=article)
