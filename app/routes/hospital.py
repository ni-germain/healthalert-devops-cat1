import secrets
from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify, request

from app.errors import ApiError
from app.services.authentication import (
    admin_required,
    csrf_protected,
    current_account,
    require_json_object,
    role_required,
)
from app.services.request_workflow import (
    active_ambulance_assignments,
    approve_request,
    effective_ambulance_record,
    effective_bed_record,
    make_notification,
    request_by_id,
)
from app.services.resources import (
    is_hospital_facility,
    normalize_ambulance_update,
    normalize_bed_update,
    normalize_staff_update,
)
from app.services.workflow_state import deliver_notification, expire_reservations


hospital_api = Blueprint("hospital_api", __name__, url_prefix="/api")
STAFF_ROLES = ("super_admin", "hospital_admin", "hospital_staff")


def _store():
    return current_app.extensions["healthalert_store"]


def _scoped_hospital_id(account):
    if account["role"] == "super_admin":
        chosen = request.args.get("hospital_id")
        if not chosen:
            raise ApiError(400, "hospital_required", "Super Administrators must select a hospital.")
        return chosen
    return account.get("hospital_id")


def _assert_scope(record, account):
    if account["role"] != "super_admin" and record.get("hospital_id") != account.get("hospital_id"):
        raise ApiError(404, "request_not_found", "No request matches that ID.")


def _staff_request(record):
    return {key: value for key, value in record.items() if key != "phone_hash"}


def _record_by_hospital(filename, hospital_id):
    record = next(
        (row for row in _store().read(filename) if row.get("hospital_id") == hospital_id),
        None,
    )
    return record if record and record.get("last_updated") else None


def _raw_record_by_hospital(filename, hospital_id):
    return next(
        (row for row in _store().read(filename) if row.get("hospital_id") == hospital_id),
        None,
    )


def _resource_payload(hospital_id):
    raw_records = {
        "beds": _raw_record_by_hospital("beds.json", hospital_id),
        "medical_staff": _raw_record_by_hospital("medical_staff.json", hospital_id),
        "ambulances": _raw_record_by_hospital("ambulances.json", hospital_id),
    }
    beds = _record_by_hospital("beds.json", hospital_id)
    medical_staff = _record_by_hospital("medical_staff.json", hospital_id)
    ambulances = _record_by_hospital("ambulances.json", hospital_id)
    hospitals = _store().read("hospitals.json")
    hospital = next((row for row in hospitals if row["hospital_id"] == hospital_id), None)
    if hospital is None or not is_hospital_facility(hospital):
        raise ApiError(404, "hospital_not_found", "No hospital record matches that ID.")
    workflow = _store().read("workflow.json")
    if beds:
        beds = effective_bed_record(beds, workflow)
        beds["report_status"] = "reported"
        bed_report = dict(beds)
        bed_report["occupied_beds"] = (
            beds["occupied_beds"]
            - sum(
                row.get("bed_count", 1)
                for row in workflow["requests"]
                if row.get("type") == "beds"
                and row.get("hospital_id") == hospital_id
                and row.get("capacity_state") == "occupied"
                and row.get("status") in {"Approved", "In Progress"}
            )
        )
        bed_report["icu_occupied"] = max(
            0,
            bed_report["icu_occupied"]
            - sum(
                row.get("bed_count", 1)
                for row in workflow["requests"]
                if row.get("type") == "beds"
                and row.get("hospital_id") == hospital_id
                and row.get("bed_category") == "ICU"
                and row.get("capacity_state") == "occupied"
                and row.get("status") in {"Approved", "In Progress"}
            ),
        )
        bed_report["emergency_occupied"] = max(
            0,
            bed_report["emergency_occupied"]
            - sum(
                row.get("bed_count", 1)
                for row in workflow["requests"]
                if row.get("type") == "beds"
                and row.get("hospital_id") == hospital_id
                and row.get("bed_category") == "Emergency"
                and row.get("capacity_state") == "occupied"
                and row.get("status") in {"Approved", "In Progress"}
            ),
        )
    if ambulances:
        ambulances = effective_ambulance_record(ambulances, workflow)
        ambulances["report_status"] = "reported"
        ambulance_report = dict(ambulances)
        active = active_ambulance_assignments(workflow, hospital_id)
        ambulance_report["assigned"] -= sum(
            row["ambulance"]["status"] == "Assigned" for row in active
        )
        ambulance_report["responding"] -= sum(
            row["ambulance"]["status"] == "Responding" for row in active
        )
        ambulance_report["available"] += len(active)
    if not beds:
        bed_report = {"report_status": "not_reported"}
    staff_report = (
        {**medical_staff, "report_status": "reported"}
        if medical_staff
        else {"report_status": "not_reported"}
    )
    if not ambulances:
        ambulance_report = {"report_status": "not_reported"}
    resource_reports = [
        {
            **report,
            "resource_type": resource_type,
        }
        for resource_type, record in raw_records.items()
        for report in (record or {}).get("reports", [])
    ]
    return {
        "hospital_id": hospital_id,
        "hospital_name": hospital["name"],
        "beds": beds or {"report_status": "not_reported"},
        "medical_staff": medical_staff or {"report_status": "not_reported"},
        "ambulances": ambulances or {"report_status": "not_reported"},
        "bed_report": bed_report,
        "staff_report": staff_report,
        "ambulance_report": ambulance_report,
        "resource_reports": resource_reports,
    }


def _submit_hospital_resource_report(
    filename, resource_type, hospital_id, payload, normalize, actor
):
    hospital = next(
        (row for row in _store().read("hospitals.json") if row["hospital_id"] == hospital_id),
        None,
    )
    if hospital is None:
        raise ApiError(404, "hospital_not_found", "No hospital record matches that ID.")
    normalized = normalize(payload, hospital_id, actor)
    report = {
        "report_id": secrets.token_urlsafe(18),
        "resource_type": resource_type,
        "status": "pending",
        "data": normalized,
        "submitted_at": datetime.now(timezone.utc).isoformat(),
        "submitted_by": actor,
        "decision_at": None,
        "decision_by": None,
    }

    def update(records):
        index = next(
            (i for i, row in enumerate(records) if row["hospital_id"] == hospital_id),
            None,
        )
        if index is None:
            records.append(
                {
                    "hospital_id": hospital_id,
                    "last_updated": None,
                    "reports": [report],
                }
            )
        else:
            existing_reports = records[index].setdefault("reports", [])
            if any(item.get("status") == "pending" for item in existing_reports):
                raise ApiError(
                    409,
                    "resource_report_pending",
                    "A report for this resource is already awaiting review.",
                )
            existing_reports.append(report)
        return records, report

    return _store().mutate(
        filename,
        update,
        actor=actor,
        action="submit_resource_report",
        resource_id=report["report_id"],
    )


@hospital_api.get("/hospital/resources")
@role_required(*STAFF_ROLES)
def hospital_resources():
    expire_reservations(_store())
    hospital_id = _scoped_hospital_id(current_account())
    return jsonify(resources=_resource_payload(hospital_id))


@hospital_api.put("/hospital/resources/beds")
@role_required(*STAFF_ROLES)
@csrf_protected
def hospital_update_beds():
    actor = current_account()
    hospital_id = actor["hospital_id"]
    if actor["role"] == "super_admin":
        hospital_id = require_json_object().get("hospital_id")
        payload = request.get_json()
    else:
        payload = require_json_object()
    if not hospital_id:
        raise ApiError(400, "hospital_required", "Choose a hospital.")
    report = _submit_hospital_resource_report(
        "beds.json",
        "beds",
        hospital_id,
        payload,
        normalize_bed_update,
        actor["email"],
    )
    return jsonify(report=report, message="Resource report submitted for Super Administrator review.")


@hospital_api.put("/hospital/resources/medical-staff")
@role_required(*STAFF_ROLES)
@csrf_protected
def hospital_update_medical_staff():
    actor = current_account()
    payload = require_json_object()
    hospital_id = actor["hospital_id"]
    if actor["role"] == "super_admin":
        hospital_id = payload.get("hospital_id")
    if not hospital_id:
        raise ApiError(400, "hospital_required", "Choose a hospital.")
    report = _submit_hospital_resource_report(
        "medical_staff.json",
        "medical_staff",
        hospital_id,
        payload,
        normalize_staff_update,
        actor["email"],
    )
    return jsonify(report=report, message="Resource report submitted for Super Administrator review.")


@hospital_api.put("/hospital/resources/ambulances")
@role_required(*STAFF_ROLES)
@csrf_protected
def hospital_update_ambulances():
    actor = current_account()
    payload = require_json_object()
    if payload.get("action") == "return":
        request_id = payload.get("request_id")
        result = {}

        def mark_returned(state):
            record = request_by_id(state, request_id)
            if record is None or record.get("type") != "ambulances":
                raise ApiError(404, "request_not_found", "No ambulance request matches that ID.")
            _assert_scope(record, actor)
            ambulance = record.get("ambulance") or {}
            if ambulance.get("status") not in {"Assigned", "Responding"}:
                raise ApiError(409, "ambulance_not_active", "Only an assigned or responding ambulance can be marked returned.")
            ambulance["status"] = "Available"
            ambulance["returned_at"] = datetime.now(timezone.utc).isoformat()
            ambulance["returned_by"] = actor["email"]
            record["updated_at"] = ambulance["returned_at"]
            result["request"] = record
            return state, record

        saved = _store().mutate(
            "workflow.json",
            mark_returned,
            actor=actor["email"],
            action="ambulance_returned",
            resource_id=request_id,
        )
        return jsonify(request=_staff_request(saved), resources=_resource_payload(saved["hospital_id"]))
    hospital_id = actor["hospital_id"]
    if actor["role"] == "super_admin":
        hospital_id = payload.get("hospital_id")
    if not hospital_id:
        raise ApiError(400, "hospital_required", "Choose a hospital.")
    report = _submit_hospital_resource_report(
        "ambulances.json",
        "ambulances",
        hospital_id,
        payload,
        normalize_ambulance_update,
        actor["email"],
    )
    return jsonify(report=report, message="Resource report submitted for Super Administrator review.")


@hospital_api.put("/hospital/resources/appointments")
@role_required(*STAFF_ROLES)
@csrf_protected
def hospital_set_appointment_capacity():
    actor = current_account()
    payload = require_json_object()
    hospital_id = actor["hospital_id"] or payload.get("hospital_id")
    department = payload.get("department")
    capacity = payload.get("capacity")
    if not isinstance(department, str) or not department.strip() or len(department.strip()) > 100:
        raise ApiError(400, "invalid_department", "department must be 1 to 100 characters.")
    if isinstance(capacity, bool) or not isinstance(capacity, int) or not 1 <= capacity <= 100:
        raise ApiError(400, "invalid_capacity", "capacity must be a whole number from 1 to 100.")
    if not hospital_id:
        raise ApiError(400, "hospital_required", "Choose a hospital.")
    _assert_scope({"hospital_id": hospital_id}, actor)
    if not any(row["hospital_id"] == hospital_id for row in _store().read("hospitals.json")):
        raise ApiError(404, "hospital_not_found", "No hospital record matches that ID.")

    def update(state):
        occupied_slots = {}
        for request_record in state["requests"]:
            if (
                request_record["type"] == "appointments"
                and request_record["hospital_id"] == hospital_id
                and request_record["department"].casefold() == department.strip().casefold()
                and request_record["status"] in {"Approved", "In Progress"}
            ):
                slot = request_record["preferred_at"]
                occupied_slots[slot] = occupied_slots.get(slot, 0) + 1
        if any(booked > capacity for booked in occupied_slots.values()):
            raise ApiError(409, "capacity_below_bookings", "Capacity cannot be lower than already approved appointments.")
        entry = next(
            (
                row
                for row in state["appointment_capacities"]
                if row["hospital_id"] == hospital_id
                and row["department"].casefold() == department.strip().casefold()
            ),
            None,
        )
        if entry is None:
            state["appointment_capacities"].append(
                {"hospital_id": hospital_id, "department": department.strip(), "capacity": capacity}
            )
        else:
            entry["capacity"] = capacity
            entry["department"] = department.strip()
        return state, capacity

    saved = _store().mutate(
        "workflow.json",
        update,
        actor=actor["email"],
        action="configure_appointment_capacity",
        resource_id=f"{hospital_id}:{department.strip()}",
    )
    return jsonify(hospital_id=hospital_id, department=department.strip(), capacity=saved)


@hospital_api.get("/admin/requests")
@role_required(*STAFF_ROLES)
def list_requests():
    expire_reservations(_store())
    actor = current_account()
    request_type = request.args.get("type")
    status = request.args.get("status")
    records = _store().read("workflow.json")["requests"]
    if actor["role"] != "super_admin":
        records = [row for row in records if row.get("hospital_id") == actor["hospital_id"]]
    if request_type:
        records = [row for row in records if row.get("type") == request_type]
    if status:
        records = [row for row in records if row.get("status") == status]
    return jsonify(items=[_staff_request(row) for row in sorted(records, key=lambda row: row["created_at"], reverse=True)])


@hospital_api.get("/admin/requests/<request_id>")
@role_required(*STAFF_ROLES)
def get_request(request_id):
    record = next(
        (row for row in _store().read("workflow.json")["requests"] if row["request_id"] == request_id),
        None,
    )
    if record is None:
        raise ApiError(404, "request_not_found", "No request matches that ID.")
    _assert_scope(record, current_account())
    return jsonify(request=_staff_request(record))


@hospital_api.put("/admin/requests/<request_id>/approve")
@role_required(*STAFF_ROLES)
@csrf_protected
def approve_hospital_request(request_id):
    actor = current_account()
    payload = require_json_object()
    expire_reservations(_store())
    notification_holder = {}
    request_holder = {}

    def approve(state, related):
        record = request_by_id(state, request_id)
        if record is None:
            raise ApiError(404, "request_not_found", "No request matches that ID.")
        _assert_scope(record, actor)
        result, notification = approve_request(state, request_id, actor["email"], related, payload)
        notification_holder["item"] = notification
        request_holder["item"] = result
        return state, result

    saved = _store().mutate_with_data(
        "workflow.json",
        ("beds.json", "ambulances.json"),
        approve,
        actor=actor["email"],
        action="approve",
        resource_id=request_id,
    )
    notification = deliver_notification(
        _store(),
        notification_holder["item"]["notification_id"],
        request_holder["item"],
        current_app.config,
        actor["email"],
    )
    return jsonify(request=_staff_request(saved), notification=notification)


@hospital_api.put("/admin/requests/<request_id>/reject")
@role_required(*STAFF_ROLES)
@csrf_protected
def reject_hospital_request(request_id):
    actor = current_account()
    payload = require_json_object()
    reason = payload.get("reason")
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 1000:
        raise ApiError(400, "rejection_reason_required", "Provide a rejection reason of up to 1000 characters.")
    notification_holder = {}

    def reject(state):
        record = request_by_id(state, request_id)
        if record is None:
            raise ApiError(404, "request_not_found", "No request matches that ID.")
        _assert_scope(record, actor)
        if record["status"] not in {"Pending", "Under Review"}:
            raise ApiError(409, "request_not_pending", "Only pending or reviewed requests can be rejected.")
        record["status"] = "Rejected"
        record["response"] = reason.strip()
        record["updated_at"] = datetime.now(timezone.utc).isoformat()
        record["decision_at"] = record["updated_at"]
        record["decision_by"] = actor["email"]
        record["capacity_state"] = "released"
        notification = make_notification(
            record,
            f"The hospital rejected your request: {reason.strip()}",
            "If you need urgent help, contact the hospital directly or call the official emergency services.",
            actor["email"],
            notification_type="rejected",
        )
        state["notifications"].append(notification)
        notification_holder["item"] = notification
        return state, record

    saved = _store().mutate(
        "workflow.json",
        reject,
        actor=actor["email"],
        action="reject",
        resource_id=request_id,
    )
    notification = deliver_notification(
        _store(),
        notification_holder["item"]["notification_id"],
        saved,
        current_app.config,
        actor["email"],
    )
    return jsonify(request=_staff_request(saved), notification=notification)


@hospital_api.put("/admin/requests/<request_id>/status")
@role_required(*STAFF_ROLES)
@csrf_protected
def update_request_status(request_id):
    actor = current_account()
    payload = require_json_object()
    status = payload.get("status")
    if status not in {"Under Review", "In Progress", "Completed", "Cancelled"}:
        raise ApiError(400, "invalid_status", "Choose a supported request status.")
    holder = {}

    def update(state):
        record = request_by_id(state, request_id)
        if record is None:
            raise ApiError(404, "request_not_found", "No request matches that ID.")
        _assert_scope(record, actor)
        if status == "Under Review" and record["status"] != "Pending":
            raise ApiError(409, "invalid_transition", "Only pending requests can move under review.")
        if status == "In Progress" and record["status"] != "Approved":
            raise ApiError(409, "invalid_transition", "Only approved requests can move in progress.")
        if status in {"Completed", "Cancelled"} and record["status"] not in {"Approved", "In Progress"}:
            raise ApiError(409, "invalid_transition", "Only approved or active requests can be completed or cancelled.")
        if record["type"] == "ambulances" and status in {"Completed", "Cancelled"} and (
            (record.get("ambulance") or {}).get("status") in {"Assigned", "Responding"}
        ):
            raise ApiError(409, "ambulance_still_active", "Mark the ambulance Available only after it has returned before closing the request.")
        if record["type"] == "beds":
            if status == "In Progress":
                record["capacity_state"] = "occupied"
            elif status in {"Completed", "Cancelled"}:
                record["capacity_state"] = "released"
        record["status"] = status
        record["updated_at"] = datetime.now(timezone.utc).isoformat()
        if status == "Completed":
            record["response"] = "The hospital marked this request completed."
        elif status == "Cancelled":
            record["response"] = "The hospital cancelled this request and released any reservation."
        messages = {
            "Under Review": (
                "The hospital is reviewing your request.",
                "The hospital will contact you if more information is needed.",
            ),
            "In Progress": (
                "The hospital has started processing your request.",
                "Follow the hospital's instructions and contact it if your circumstances change.",
            ),
            "Completed": (
                "The hospital marked your request completed.",
                "Contact the hospital directly if you need further assistance.",
            ),
            "Cancelled": (
                "The hospital cancelled your request and released any reservation.",
                "Contact the hospital if you believe this was done in error.",
            ),
        }
        message, next_steps = messages[status]
        notification = make_notification(
            record,
            message,
            next_steps,
            actor["email"],
            notification_type=status.casefold().replace(" ", "_"),
        )
        state["notifications"].append(notification)
        holder["notification_id"] = notification["notification_id"]
        return state, record

    saved = _store().mutate(
        "workflow.json",
        update,
        actor=actor["email"],
        action="update_status",
        resource_id=request_id,
    )
    notification = deliver_notification(
        _store(),
        holder["notification_id"],
        saved,
        current_app.config,
        actor["email"],
    )
    return jsonify(request=_staff_request(saved), notification=notification)


@hospital_api.put("/admin/requests/<request_id>/information")
@role_required(*STAFF_ROLES)
@csrf_protected
def request_additional_information(request_id):
    actor = current_account()
    payload = require_json_object()
    message = payload.get("message")
    if not isinstance(message, str) or not message.strip() or len(message.strip()) > 1000:
        raise ApiError(400, "message_required", "Provide an information request message.")
    holder = {}

    def update(state):
        record = request_by_id(state, request_id)
        if record is None:
            raise ApiError(404, "request_not_found", "No request matches that ID.")
        _assert_scope(record, actor)
        if record["status"] not in {"Pending", "Under Review"}:
            raise ApiError(409, "request_not_pending", "Additional information can be requested only for an open request.")
        record["status"] = "Under Review"
        record["response"] = message.strip()
        record["updated_at"] = datetime.now(timezone.utc).isoformat()
        notification = make_notification(
            record,
            f"The hospital needs more information: {message.strip()}",
            "Contact the hospital using its verified contact details. Do not send sensitive medical records through this public tracking page.",
            actor["email"],
            notification_type="information_requested",
        )
        state["notifications"].append(notification)
        holder["notification"] = notification
        return state, record

    saved = _store().mutate(
        "workflow.json",
        update,
        actor=actor["email"],
        action="request_information",
        resource_id=request_id,
    )
    notification = deliver_notification(
        _store(),
        holder["notification"]["notification_id"],
        saved,
        current_app.config,
        actor["email"],
    )
    return jsonify(request=_staff_request(saved), notification=notification)


@hospital_api.put("/admin/requests/<request_id>/reschedule")
@role_required(*STAFF_ROLES)
@csrf_protected
def reschedule_appointment(request_id):
    actor = current_account()
    payload = require_json_object()
    date_value = payload.get("preferred_date")
    time_value = payload.get("preferred_time")
    if not isinstance(date_value, str) or not isinstance(time_value, str):
        raise ApiError(400, "invalid_datetime", "A new appointment date and time are required.")
    from app.services.request_workflow import _future_datetime

    preferred_at = _future_datetime(date_value, time_value)
    holder = {}

    def update(state):
        record = request_by_id(state, request_id)
        if record is None:
            raise ApiError(404, "request_not_found", "No request matches that ID.")
        _assert_scope(record, actor)
        if record["type"] != "appointments" or record["status"] != "Approved":
            raise ApiError(409, "not_reschedulable", "Only approved appointments can be rescheduled.")
        active = [
            row
            for row in state["requests"]
            if row["request_id"] != request_id
            and row["type"] == "appointments"
            and row["hospital_id"] == record["hospital_id"]
            and row["department"].casefold() == record["department"].casefold()
            and row["preferred_at"] == preferred_at
            and row["status"] in {"Approved", "In Progress"}
        ]
        configured = next(
            (
                row["capacity"]
                for row in state["appointment_capacities"]
                if row["hospital_id"] == record["hospital_id"]
                and row["department"].casefold() == record["department"].casefold()
            ),
            1,
        )
        if len(active) >= configured:
            raise ApiError(409, "appointment_slot_full", "That appointment slot is already occupied.")
        record["preferred_date"] = date_value
        record["preferred_time"] = time_value
        record["preferred_at"] = preferred_at
        record["updated_at"] = datetime.now(timezone.utc).isoformat()
        record["response"] = f"Your appointment was rescheduled to {date_value} at {time_value}."
        notification = make_notification(
            record,
            record["response"],
            "Contact the hospital if you cannot attend the new appointment time.",
            actor["email"],
            notification_type="rescheduled",
        )
        state["notifications"].append(notification)
        holder["notification"] = notification
        return state, record

    saved = _store().mutate(
        "workflow.json",
        update,
        actor=actor["email"],
        action="reschedule",
        resource_id=request_id,
    )
    notification = deliver_notification(
        _store(),
        holder["notification"]["notification_id"],
        saved,
        current_app.config,
        actor["email"],
    )
    return jsonify(request=_staff_request(saved), notification=notification)


@hospital_api.put("/admin/requests/<request_id>/assign")
@admin_required
@csrf_protected
def assign_unassigned_ambulance_request(request_id):
    payload = require_json_object()
    hospital_id = payload.get("hospital_id")
    hospital = next(
        (row for row in _store().read("hospitals.json") if row["hospital_id"] == hospital_id),
        None,
    )
    if hospital is None:
        raise ApiError(400, "invalid_hospital", "Choose a registered hospital.")

    def assign(state):
        record = request_by_id(state, request_id)
        if record is None or record.get("type") != "ambulances" or not record.get("unassigned"):
            raise ApiError(404, "request_not_found", "No unassigned ambulance request matches that ID.")
        record["hospital_id"] = hospital_id
        record["hospital_name"] = hospital["name"]
        record["unassigned"] = False
        record["updated_at"] = datetime.now(timezone.utc).isoformat()
        return state, record

    saved = _store().mutate(
        "workflow.json",
        assign,
        actor=current_account()["email"],
        action="assign_hospital",
        resource_id=request_id,
    )
    return jsonify(request=_staff_request(saved))


@hospital_api.get("/notifications")
@role_required(*STAFF_ROLES)
def notifications():
    actor = current_account()
    rows = _store().read("workflow.json")["notifications"]
    if actor["role"] != "super_admin":
        rows = [row for row in rows if row.get("hospital_id") == actor["hospital_id"]]
    return jsonify(items=sorted(rows, key=lambda row: row["created_at"], reverse=True))


@hospital_api.put("/notifications/<notification_id>/read")
@role_required(*STAFF_ROLES)
@csrf_protected
def mark_notification_read(notification_id):
    actor = current_account()

    def update(state):
        notification = next(
            (row for row in state["notifications"] if row["notification_id"] == notification_id),
            None,
        )
        if notification is None or (
            actor["role"] != "super_admin"
            and notification.get("hospital_id") != actor["hospital_id"]
        ):
            raise ApiError(404, "notification_not_found", "No notification matches that ID.")
        notification["read_by_staff"] = {
            "account": actor["email"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        return state, notification

    saved = _store().mutate(
        "workflow.json",
        update,
        actor=actor["email"],
        action="mark_notification_read",
        resource_id=notification_id,
    )
    return jsonify(notification=saved)
