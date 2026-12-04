import smtplib
from datetime import datetime, timezone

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
    is_hospital_facility,
    normalize_staff_update,
)
from app.services.notification_delivery import (
    check_smtp_connection,
    email_configuration_status,
)
from app.services.request_workflow import (
    effective_ambulance_record,
    effective_bed_record,
)


admin_api = Blueprint("admin_api", __name__, url_prefix="/api/admin")
RESOURCE_TYPES = {
    "beds": ("beds.json", normalize_bed_update),
    "medical_staff": ("medical_staff.json", normalize_staff_update),
    "ambulances": ("ambulances.json", normalize_ambulance_update),
}


def _store():
    return current_app.extensions["healthalert_store"]


def _actor():
    return current_account()["email"]


def _update_hospital_resource(filename, hospital_id, payload, normalize, result_key):
    verification_note = payload.get("verification_note")
    if payload.get("verified") is not True:
        raise ApiError(
            400,
            "resource_verification_required",
            "Confirm that the resource figures were verified before publishing.",
        )
    if not isinstance(verification_note, str) or not verification_note.strip() or len(verification_note.strip()) > 300:
        raise ApiError(
            400,
            "verification_note_required",
            "Provide a short verification source or method of up to 300 characters.",
        )
    actor = _actor()
    hospital = next(
        (row for row in _store().read("hospitals.json") if row["hospital_id"] == hospital_id),
        None,
    )
    if not hospital or not is_hospital_facility(hospital):
        raise ApiError(404, "hospital_not_found", "No hospital record matches that ID.")
    record = normalize(payload, hospital_id, actor)
    verified_at = datetime.now(timezone.utc).isoformat()
    record.update(
        {
            "verified_by": actor,
            "verified_at": verified_at,
            "verification_note": verification_note.strip(),
            "published_by": actor,
            "published_at": verified_at,
        }
    )

    def update(records, related):
        state = related["workflow.json"]
        existing = next(
            (row for row in records if row["hospital_id"] == hospital_id),
            None,
        )
        if existing and any(
            item.get("status") == "pending"
            for item in existing.get("reports", [])
        ):
            raise ApiError(
                409,
                "resource_report_pending",
                "Review the pending hospital report before publishing a replacement.",
            )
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
        record["reports"] = existing.get("reports", []) if existing else []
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
    records_by_type = {
        resource_type: _store().read(filename)
        for resource_type, (filename, _normalize) in RESOURCE_TYPES.items()
    }
    workflow = _store().read("workflow.json")
    items = []
    report_history = []
    for hospital in hospitals:
        hospital_id = hospital["hospital_id"]
        row = {"hospital_id": hospital_id, "hospital_name": hospital["name"]}
        for key, records in records_by_type.items():
            record = next(
                (item for item in records if item["hospital_id"] == hospital_id),
                None,
            )
            for report in (record or {}).get("reports", []):
                report_history.append(
                    {
                        **report,
                        "resource_type": key,
                        "hospital_id": hospital_id,
                        "hospital_name": hospital["name"],
                    }
                )
            if record and record.get("last_updated"):
                published = {**record, "report_status": "reported"}
                if key == "beds":
                    published = effective_bed_record(published, workflow)
                elif key == "ambulances":
                    published = effective_ambulance_record(published, workflow)
                if key == "medical_staff":
                    published.setdefault(
                        "total_reported_staff",
                        published.get("doctors_on_duty", 0)
                        + published.get("nurses_on_duty", 0),
                    )
                published = {
                    field: value
                    for field, value in published.items()
                    if field
                    not in {
                        "reports",
                        "verified_by",
                        "verified_at",
                        "verification_note",
                    }
                }
                row[key] = published
            else:
                row[key] = {
                    "hospital_id": hospital_id,
                    "report_status": "not_reported",
                }
        items.append(row)
    report_history.sort(key=lambda item: item.get("submitted_at", ""), reverse=True)
    pending = [row for row in report_history if row["status"] == "pending"]
    return jsonify(items=items, reports=report_history, pending_reports=pending)


@admin_api.get("/email/status")
@admin_required
def email_status():
    return jsonify(status=email_configuration_status(current_app.config))


@admin_api.post("/email/test")
@admin_required
@csrf_protected
def test_email_connection():
    status = email_configuration_status(current_app.config)
    if status == "not_configured":
        return jsonify(
            status=status,
            message="Gmail SMTP is not configured. Set the MAIL_* values in .env.",
        )
    try:
        check_smtp_connection(current_app.config)
    except (OSError, smtplib.SMTPException, ValueError) as error:
        current_app.logger.warning(
            "Administrator SMTP connection test failed (%s).",
            type(error).__name__,
        )
        return jsonify(
            status="connection_failed",
            message="The SMTP connection or authentication failed. Check the local MAIL_* settings.",
        )
    current_app.logger.info("Administrator SMTP connection test succeeded.")
    return jsonify(
        status="configured",
        message="Gmail SMTP connection and authentication succeeded.",
    )


def _find_resource_report(records, report_id):
    for index, record in enumerate(records):
        for report in record.get("reports", []):
            if report.get("report_id") == report_id:
                return index, record, report
    raise ApiError(404, "resource_report_not_found", "No resource report matches that ID.")


def _approve_report_resource(resource_type, report, hospital_id, state):
    filename, normalize = RESOURCE_TYPES[resource_type]
    normalized = normalize(report["data"], hospital_id, report["submitted_by"])
    if filename == "beds.json":
        effective = effective_bed_record(normalized, state)
        if min(
            effective["available_beds"],
            effective["general_available"],
            effective["icu_available"],
            effective["emergency_available"],
        ) < 0:
            raise ApiError(
                409,
                "resource_in_use",
                "The report cannot reduce capacity below current reservations or occupancy.",
            )
    elif filename == "ambulances.json":
        effective = effective_ambulance_record(normalized, state)
        if effective["available"] < 0:
            raise ApiError(
                409,
                "resource_in_use",
                "The report cannot reduce availability below active assignments.",
            )
    return normalized


@admin_api.put("/resource-reports/<resource_type>/<report_id>/approve")
@admin_required
@csrf_protected
def approve_resource_report(resource_type, report_id):
    if resource_type not in RESOURCE_TYPES:
        raise ApiError(404, "resource_type_not_found", "That resource type is not supported.")
    payload = require_json_object()
    verification_note = payload.get("verification_note")
    if payload.get("verified") is not True:
        raise ApiError(
            400,
            "resource_verification_required",
            "Confirm that the report was verified before publishing.",
        )
    if not isinstance(verification_note, str) or not verification_note.strip() or len(verification_note.strip()) > 300:
        raise ApiError(
            400,
            "verification_note_required",
            "Provide a short verification source or method of up to 300 characters.",
        )
    filename, _normalize = RESOURCE_TYPES[resource_type]
    actor = _actor()

    def approve(records, related):
        index, record, report = _find_resource_report(records, report_id)
        if report["status"] != "pending":
            raise ApiError(409, "resource_report_not_pending", "Only pending resource reports can be approved.")
        hospital_id = record["hospital_id"]
        normalized = _approve_report_resource(
            resource_type,
            report,
            hospital_id,
            related["workflow.json"],
        )
        decided_at = datetime.now(timezone.utc).isoformat()
        report.update(
            {
                "status": "approved",
                "decision_at": decided_at,
                "decision_by": actor,
                "verification_note": verification_note.strip(),
            }
        )
        normalized.update(
            {
                "reports": record["reports"],
                "verified_by": actor,
                "verified_at": decided_at,
                "verification_note": verification_note.strip(),
                "published_by": actor,
                "published_at": decided_at,
            }
        )
        records[index] = normalized
        return records, {"report": report, "resource": normalized}

    result = _store().mutate_with_data(
        filename,
        ("workflow.json",),
        approve,
        actor=actor,
        action="approve_resource_report",
        resource_id=report_id,
    )
    return jsonify(report=result["report"], resource=result["resource"])


@admin_api.put("/resource-reports/<resource_type>/<report_id>/reject")
@admin_required
@csrf_protected
def reject_resource_report(resource_type, report_id):
    if resource_type not in RESOURCE_TYPES:
        raise ApiError(404, "resource_type_not_found", "That resource type is not supported.")
    payload = require_json_object()
    reason = payload.get("reason")
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 1000:
        raise ApiError(400, "rejection_reason_required", "Provide a rejection reason of up to 1000 characters.")
    filename, _normalize = RESOURCE_TYPES[resource_type]
    actor = _actor()

    def reject(records):
        _index, _record, report = _find_resource_report(records, report_id)
        if report["status"] != "pending":
            raise ApiError(409, "resource_report_not_pending", "Only pending resource reports can be rejected.")
        report.update(
            {
                "status": "rejected",
                "decision_at": datetime.now(timezone.utc).isoformat(),
                "decision_by": actor,
                "rejection_reason": reason.strip(),
            }
        )
        return records, report

    report = _store().mutate(
        filename,
        reject,
        actor=actor,
        action="reject_resource_report",
        resource_id=report_id,
    )
    return jsonify(report=report)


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
