import hmac
import re
from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify, request

from app.errors import ApiError
from app.services.authentication import csrf_protected, require_json_object
from app.services.request_workflow import (
    make_notification,
    make_patient_request,
    new_workflow,
    phone_digest,
    request_by_reference,
)
from app.services.resources import is_hospital_facility
from app.services.workflow_state import deliver_notification, expire_reservations


requests_api = Blueprint("requests_api", __name__, url_prefix="/api")


def _store():
    return current_app.extensions["healthalert_store"]


def _hospital(hospital_id):
    if not hospital_id:
        return None
    return next(
        (row for row in _store().read("hospitals.json") if row["hospital_id"] == hospital_id),
        None,
    )


def _check_district(payload, hospital):
    district = payload.get("district")
    if district not in {"Gasabo", "Kicukiro", "Nyarugenge"}:
        raise ApiError(400, "invalid_district", "Choose Gasabo, Kicukiro, or Nyarugenge.")
    if hospital and district != hospital["district"]:
        raise ApiError(400, "district_hospital_mismatch", "The selected hospital does not belong to that district.")


def _phone_matches(phone, secret_key, stored_hash):
    if not isinstance(phone, str):
        return False
    digits = re.sub(r"\D", "", phone)
    if not 7 <= len(digits) <= 24:
        return False
    return hmac.compare_digest(phone_digest(digits, secret_key), stored_hash or "")


def _track_request(reference_number):
    phone = request.headers.get("X-Request-Phone", "")
    state = _store().read("workflow.json")
    record = request_by_reference(state, reference_number)
    if record is None or not _phone_matches(phone, current_app.config["SECRET_KEY"], record["phone_hash"]):
        raise ApiError(404, "request_not_found", "No request matches those tracking details.")
    notifications = [
        {
            key: row.get(key)
            for key in (
                "notification_id",
                "type",
                "service",
                "hospital_name",
                "message",
                "next_steps",
                "created_at",
                "channels",
            )
        }
        for row in state["notifications"]
        if row["request_id"] == record["request_id"]
    ]
    summary = {
        "reference_number": record["reference_number"],
        "request_type": record["type"],
        "hospital_name": record["hospital_name"],
        "submitted_at": record["created_at"],
        "status": record["status"],
        "response": record.get("response"),
        "notifications": notifications,
    }
    if record["type"] == "beds":
        summary["service_details"] = {
            "bed_category": record["bed_category"],
            "preferred_at": record["preferred_at"],
            "capacity_state": record.get("capacity_state"),
        }
    elif record["type"] == "appointments":
        summary["service_details"] = {
            "department": record["department"],
            "preferred_date": record["preferred_date"],
            "preferred_time": record["preferred_time"],
        }
    else:
        summary["service_details"] = {
            "ambulance_status": (record.get("ambulance") or {}).get("status"),
            "ambulance_identifier": (record.get("ambulance") or {}).get("identifier"),
        }
    return summary, record


def _submit_request(record):
    instructions = {
        "appointments": (
            "The hospital will review your appointment request and confirm the visit details.",
            "Wait for hospital confirmation before travelling. Contact the hospital if your preferred time is urgent.",
        ),
        "beds": (
            "The hospital will review your bed request. A bed is not reserved until hospital staff approve it.",
            "Contact the hospital before travelling. A bed request through this platform is not an admission confirmation.",
        ),
        "ambulances": (
            "The request is awaiting an authorised hospital response.",
            "This platform does not dispatch an ambulance. For immediate emergencies, contact official emergency services.",
        ),
    }
    message, next_steps = instructions[record["type"]]
    holder = {}

    def add(state):
        if any(
            row["reference_number"] == record["reference_number"]
            for row in state["requests"]
        ):
            raise ApiError(
                409,
                "reference_collision",
                "The request reference could not be generated. Try again.",
            )
        notification = make_notification(
            record,
            message,
            next_steps,
            "patient",
            notification_type="submitted",
        )
        notification["channels"]["sms"] = "not_requested"
        state["requests"].append(record)
        state["notifications"].append(notification)
        holder["notification_id"] = notification["notification_id"]
        return state, record

    saved = _store().mutate(
        "workflow.json",
        add,
        actor="patient",
        action="submit",
        resource_id=record["request_id"],
    )
    notification = deliver_notification(
        _store(),
        holder["notification_id"],
        saved,
        current_app.config,
        "system",
        channels_to_send=("email",),
    )
    email_status = notification["channels"]["email"]
    email_message = {
        "sent": " Gmail accepted the acknowledgement email.",
        "failed": " Email delivery failed, but your request was saved.",
        "not_configured": " Email is not configured; your request was saved.",
        "not_provided": "",
    }.get(email_status, "")
    return saved, notification, email_message


@requests_api.post("/requests/beds")
@csrf_protected
def create_bed_request():
    payload = require_json_object()
    hospital_id = payload.get("hospital_id")
    hospital = _hospital(hospital_id)
    if hospital is None:
        raise ApiError(400, "hospital_required", "Choose a registered hospital.")
    if not is_hospital_facility(hospital):
        raise ApiError(400, "hospital_required", "Bed requests can only be sent to a listed hospital.")
    _check_district(payload, hospital)
    record = make_patient_request(
        "beds", payload, hospital_id, hospital["name"], current_app.config["SECRET_KEY"]
    )
    saved, notification, email_message = _submit_request(record)
    return jsonify(
        message=(
            "Your request was submitted and is Pending. Keep the reference number "
            f"to check its status.{email_message}"
        ),
        notification_channels=notification["channels"],
        request={
            "reference_number": saved["reference_number"],
            "status": saved["status"],
            "hospital_name": saved["hospital_name"],
            "request_type": saved["type"],
            "submitted_at": saved["created_at"],
        },
    ), 201


@requests_api.post("/requests/ambulances")
@csrf_protected
def create_ambulance_request():
    payload = require_json_object()
    hospital_id = payload.get("hospital_id")
    hospital = _hospital(hospital_id)
    if hospital_id and hospital is None:
        raise ApiError(400, "invalid_hospital", "Choose a registered destination hospital or leave it blank.")
    if hospital and not is_hospital_facility(hospital):
        raise ApiError(400, "invalid_hospital", "Ambulance destinations must be listed hospitals.")
    _check_district(payload, hospital)
    record = make_patient_request(
        "ambulances",
        payload,
        hospital_id,
        hospital["name"] if hospital else "Awaiting hospital assignment",
        current_app.config["SECRET_KEY"],
    )
    if not hospital_id:
        record["unassigned"] = True
    saved, notification, email_message = _submit_request(record)
    return jsonify(
        message=(
            "Your request was recorded and is Pending. This does not dispatch an "
            f"ambulance; an authorised hospital must respond.{email_message}"
        ),
        notification_channels=notification["channels"],
        request={
            "reference_number": saved["reference_number"],
            "status": saved["status"],
            "hospital_name": saved["hospital_name"],
            "request_type": saved["type"],
            "submitted_at": saved["created_at"],
        },
    ), 201


@requests_api.post("/requests/appointments")
@csrf_protected
def create_appointment_request():
    payload = require_json_object()
    hospital = _hospital(payload.get("hospital_id"))
    if hospital is None:
        raise ApiError(400, "hospital_required", "Choose a registered hospital.")
    _check_district(payload, hospital)
    record = make_patient_request(
        "appointments",
        payload,
        hospital["hospital_id"],
        hospital["name"],
        current_app.config["SECRET_KEY"],
    )
    saved, notification, email_message = _submit_request(record)
    return jsonify(
        message=(
            "Your appointment request was submitted and is Pending."
            f"{email_message}"
        ),
        notification_channels=notification["channels"],
        request={
            "reference_number": saved["reference_number"],
            "status": saved["status"],
            "hospital_name": saved["hospital_name"],
            "request_type": saved["type"],
            "submitted_at": saved["created_at"],
        },
    ), 201


@requests_api.get("/requests/<reference_number>")
def track_request(reference_number):
    expire_reservations(_store())
    summary, _record = _track_request(reference_number)
    return jsonify(request=summary)


@requests_api.post("/requests/<reference_number>/cancel")
@csrf_protected
def cancel_request(reference_number):
    phone = request.headers.get("X-Request-Phone", "")
    secret_key = current_app.config["SECRET_KEY"]
    notification_holder = {}
    request_holder = {}

    def cancel(state):
        record = request_by_reference(state, reference_number)
        if record is None or not _phone_matches(phone, secret_key, record["phone_hash"]):
            raise ApiError(404, "request_not_found", "No request matches those tracking details.")
        if record.get("capacity_state") == "occupied":
            raise ApiError(409, "request_already_admitted", "Contact the hospital to update an admitted patient's status.")
        if record["type"] == "ambulances" and (record.get("ambulance") or {}).get("status") in {"Assigned", "Responding"}:
            raise ApiError(409, "hospital_action_required", "Contact the hospital to cancel an ambulance response.")
        if record["status"] in {"Completed", "Rejected", "Cancelled"}:
            raise ApiError(409, "request_closed", "This request can no longer be cancelled.")
        record["status"] = "Cancelled"
        record["capacity_state"] = "released"
        record["response"] = "The request was cancelled by the patient."
        record["updated_at"] = datetime.now(timezone.utc).isoformat()
        notification = make_notification(
            record,
            "Your request was cancelled and any reserved capacity was released.",
            "If you still need help, submit a new request or contact the hospital directly.",
            "patient",
            notification_type="cancelled",
        )
        state["notifications"].append(notification)
        notification_holder["item"] = notification
        request_holder["item"] = record
        return state, record

    saved = _store().mutate(
        "workflow.json",
        cancel,
        actor="patient",
        action="cancel",
        resource_id=reference_number,
    )
    updated_notification = deliver_notification(
        _store(),
        notification_holder["item"]["notification_id"],
        request_holder["item"],
        current_app.config,
        "patient",
    )
    return jsonify(status=saved["status"], notification_channels=updated_notification["channels"])
