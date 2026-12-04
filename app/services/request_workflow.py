import hashlib
import hmac
import re
import secrets
from datetime import date, datetime, time, timedelta, timezone

from app.errors import ApiError


PHONE_PATTERN = re.compile(r"^\+?[0-9][0-9 ()-]{6,23}$")
REQUEST_TYPES = {"beds", "ambulances", "appointments"}
REQUEST_STATUSES = {
    "Pending",
    "Under Review",
    "Approved",
    "Rejected",
    "In Progress",
    "Completed",
    "Cancelled",
}
ACTIVE_STATUSES = {"Approved", "In Progress"}
KIGALI_TZ = timezone(timedelta(hours=2))


def new_workflow():
    return {"requests": [], "notifications": [], "appointment_capacities": []}


def _text(payload, key, *, maximum=500, required=True):
    value = payload.get(key)
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise ApiError(400, "invalid_field", f"{key} must be text.")
    value = value.strip()
    if required and not value:
        raise ApiError(400, "invalid_field", f"{key} is required.")
    if len(value) > maximum:
        raise ApiError(400, "invalid_field", f"{key} must be {maximum} characters or fewer.")
    return value


def _phone(value):
    if not isinstance(value, str):
        raise ApiError(400, "invalid_phone", "A valid phone number is required.")
    phone = value.strip()
    if not PHONE_PATTERN.fullmatch(phone):
        raise ApiError(400, "invalid_phone", "Enter a phone number containing 7 to 24 digits.")
    digits = re.sub(r"\D", "", phone)
    if not 7 <= len(digits) <= 24:
        raise ApiError(400, "invalid_phone", "Enter a phone number containing 7 to 24 digits.")
    return phone, digits


def _email(value):
    if value in (None, ""):
        return None
    if not isinstance(value, str) or len(value) > 320 or not re.fullmatch(
        r"[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,63}", value.strip()
    ):
        raise ApiError(400, "invalid_email", "Enter a valid email address for optional email updates.")
    return value.strip().casefold()


def _future_datetime(date_value, time_value, *, date_key="preferred_date", time_key="preferred_time"):
    try:
        chosen_date = date.fromisoformat(date_value)
        chosen_time = time.fromisoformat(time_value)
    except (TypeError, ValueError):
        raise ApiError(400, "invalid_datetime", f"{date_key} and {time_key} must be valid ISO date/time values.")
    chosen = datetime.combine(chosen_date, chosen_time, tzinfo=KIGALI_TZ)
    if chosen <= datetime.now(KIGALI_TZ):
        raise ApiError(400, "past_datetime", "Choose a future date and time.")
    if chosen > datetime.now(KIGALI_TZ) + timedelta(days=365):
        raise ApiError(400, "invalid_datetime", "Requests may not be scheduled more than one year ahead.")
    return chosen.isoformat()


def phone_digest(phone_digits, secret_key):
    return hmac.new(secret_key.encode("utf-8"), phone_digits.encode("utf-8"), hashlib.sha256).hexdigest()


def make_patient_request(request_type, payload, hospital_id, hospital_name, secret_key):
    if request_type not in REQUEST_TYPES:
        raise ApiError(404, "request_type_not_found", "That request type is not supported.")
    patient_name = _text(payload, "patient_name", maximum=100)
    phone, phone_digits = _phone(payload.get("phone"))
    request_record = {
        "request_id": secrets.token_hex(16),
        "reference_number": f"HA-{secrets.token_hex(16).upper()}",
        "type": request_type,
        "patient_name": patient_name,
        "phone": phone,
        "phone_hash": phone_digest(phone_digits, secret_key),
        "phone_last4": phone_digits[-4:],
        "email": _email(payload.get("email")),
        "hospital_id": hospital_id,
        "hospital_name": hospital_name,
        "status": "Pending",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "response": None,
        "decision_by": None,
        "decision_at": None,
        "capacity_state": None,
        "ambulance": None,
    }
    if request_type == "beds":
        category = _text(payload, "bed_category", maximum=20)
        if category not in {"General", "Emergency", "ICU"}:
            raise ApiError(400, "invalid_bed_category", "Bed category must be General, Emergency, or ICU.")
        preferred_at = _future_datetime(
            payload.get("preferred_date"), payload.get("preferred_time")
        )
        request_record.update(
            {
                "bed_category": category,
                "bed_count": 1,
                "preferred_at": preferred_at,
                "additional_information": _text(
                    payload, "additional_information", maximum=1000, required=False
                ),
            }
        )
    elif request_type == "ambulances":
        people = payload.get("people_count")
        if isinstance(people, bool) or not isinstance(people, int) or not 1 <= people <= 50:
            raise ApiError(400, "invalid_people_count", "people_count must be a whole number from 1 to 50.")
        request_record.update(
            {
                "current_location": _text(payload, "current_location", maximum=300),
                "destination_hospital_id": hospital_id or None,
                "emergency_description": _text(payload, "emergency_description", maximum=1000),
                "people_count": people,
            }
        )
    else:
        request_record.update(
            {
                "department": _text(payload, "department", maximum=100),
                "preferred_date": _text(payload, "preferred_date", maximum=10),
                "preferred_time": _text(payload, "preferred_time", maximum=5),
                "preferred_at": _future_datetime(
                    payload.get("preferred_date"),
                    payload.get("preferred_time"),
                ),
                "reason": _text(payload, "reason", maximum=1000),
            }
        )
    return request_record


def request_by_id(state, request_id):
    return next((row for row in state["requests"] if row["request_id"] == request_id), None)


def request_by_reference(state, reference_number):
    return next(
        (row for row in state["requests"] if row["reference_number"] == reference_number),
        None,
    )


def active_bed_reservations(state, hospital_id, category=None):
    return [
        row
        for row in state["requests"]
        if row.get("type") == "beds"
        and row.get("hospital_id") == hospital_id
        and row.get("capacity_state") == "reserved"
        and row.get("status") in ACTIVE_STATUSES
        and (category is None or row.get("bed_category") == category)
    ]


def active_occupied_bed_requests(state, hospital_id, category=None):
    return [
        row
        for row in state["requests"]
        if row.get("type") == "beds"
        and row.get("hospital_id") == hospital_id
        and row.get("capacity_state") == "occupied"
        and row.get("status") in ACTIVE_STATUSES
        and (category is None or row.get("bed_category") == category)
    ]


def active_ambulance_assignments(state, hospital_id):
    return [
        row
        for row in state["requests"]
        if row.get("type") == "ambulances"
        and row.get("hospital_id") == hospital_id
        and (row.get("ambulance") or {}).get("status") in {"Assigned", "Responding"}
        and row.get("status") in ACTIVE_STATUSES
    ]


def make_notification(request_record, message, next_steps, actor, *, notification_type):
    return {
        "notification_id": secrets.token_hex(16),
        "request_id": request_record["request_id"],
        "patient_name": request_record.get("patient_name"),
        "reference_number": request_record["reference_number"],
        "hospital_id": request_record["hospital_id"],
        "request_type": request_record["type"],
        "request_status": request_record["status"],
        "type": notification_type,
        "service": request_record["bed_category"]
        if request_record["type"] == "beds"
        else request_record["department"]
        if request_record["type"] == "appointments"
        else "Ambulance request",
        "hospital_name": request_record["hospital_name"],
        "message": message,
        "next_steps": next_steps,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "actor": actor,
        "read_by_patient": False,
        "channels": {
            "in_app": "created",
            "email": "pending" if request_record.get("email") else "not_provided",
            "sms": "pending" if request_record.get("phone") else "not_provided",
        },
    }


def expire_bed_reservations(state, actor="system"):
    now = datetime.now(timezone.utc)
    expired = []
    for request_record in state["requests"]:
        if (
            request_record.get("type") != "beds"
            or request_record.get("capacity_state") != "reserved"
            or request_record.get("status") not in ACTIVE_STATUSES
        ):
            continue
        try:
            expiry = datetime.fromisoformat(request_record["expires_at"])
        except (KeyError, TypeError, ValueError):
            continue
        if expiry > now:
            continue
        request_record["status"] = "Cancelled"
        request_record["capacity_state"] = "released"
        request_record["response"] = "The reservation expired and the capacity was released."
        request_record["updated_at"] = now.isoformat()
        notification = make_notification(
            request_record,
            "Your bed reservation expired and the reserved capacity has been released.",
            "Submit a new request or contact the hospital directly if you still need care.",
            actor,
            notification_type="reservation_expired",
        )
        state["notifications"].append(notification)
        expired.append((notification, request_record))
    return expired


def effective_bed_record(base_record, state):
    record = dict(base_record)
    hospital_id = record["hospital_id"]
    base_occupied = record["occupied_beds"]
    base_icu_occupied = record.get("icu_occupied", 0)
    base_emergency_occupied = record.get("emergency_occupied", 0)
    reservations = active_bed_reservations(state, hospital_id)
    occupied_requests = active_occupied_bed_requests(state, hospital_id)
    reserved_by_category = {
        category: sum(row.get("bed_count", 1) for row in reservations if row["bed_category"] == category)
        for category in ("General", "Emergency", "ICU")
    }
    occupied_by_category = {
        category: sum(row.get("bed_count", 1) for row in occupied_requests if row["bed_category"] == category)
        for category in ("General", "Emergency", "ICU")
    }
    for category, prefix in (("ICU", "icu"), ("Emergency", "emergency")):
        total = record.get(f"{prefix}_total", 0)
        base_category_occupied = (
            base_icu_occupied if category == "ICU" else base_emergency_occupied
        )
        occupied = base_category_occupied + occupied_by_category[category]
        reserved = reserved_by_category[category]
        record[f"{prefix}_occupied"] = occupied
        record[f"{prefix}_reserved"] = reserved
        record[f"{prefix}_available"] = total - occupied - reserved
    general_total = max(0, record["total_beds"] - record.get("icu_total", 0) - record.get("emergency_total", 0))
    general_occupied = max(
        0, base_occupied - base_icu_occupied - base_emergency_occupied
    ) + occupied_by_category["General"]
    record["general_total"] = general_total
    record["general_occupied"] = general_occupied
    record["general_reserved"] = reserved_by_category["General"]
    record["general_available"] = general_total - general_occupied - reserved_by_category["General"]
    record["occupied_beds"] = base_occupied + sum(
        row.get("bed_count", 1) for row in occupied_requests
    )
    record["reserved_beds"] = sum(row.get("bed_count", 1) for row in reservations)
    record["available_beds"] = record["total_beds"] - record["occupied_beds"] - record["reserved_beds"]
    return record


def effective_ambulance_record(base_record, state):
    record = dict(base_record)
    assignments = active_ambulance_assignments(state, record["hospital_id"])
    assigned = sum(row["ambulance"]["status"] == "Assigned" for row in assignments)
    responding = sum(row["ambulance"]["status"] == "Responding" for row in assignments)
    record["assigned"] = record.get("assigned", 0) + assigned
    record["responding"] = record.get("responding", 0) + responding
    record["available"] = record.get("available", 0) - assigned - responding
    return record


def approve_request(state, request_id, actor, related, payload):
    request_record = request_by_id(state, request_id)
    if request_record is None:
        raise ApiError(404, "request_not_found", "No request matches that ID.")
    if request_record["status"] not in {"Pending", "Under Review"}:
        raise ApiError(409, "request_not_pending", "Only pending or reviewed requests can be approved.")
    beds = related["beds.json"]
    ambulances = related["ambulances.json"]
    if request_record["type"] == "beds":
        base = next((row for row in beds if row["hospital_id"] == request_record["hospital_id"]), None)
        if base is None:
            raise ApiError(409, "resource_not_reported", "The hospital has not reported bed capacity.")
        current = effective_bed_record(base, state)
        category = request_record["bed_category"]
        available_key = {"General": "general_available", "Emergency": "emergency_available", "ICU": "icu_available"}[category]
        if current[available_key] < request_record["bed_count"]:
            raise ApiError(409, "insufficient_bed_capacity", "There is not enough available capacity in the requested bed category.")
        request_record["capacity_state"] = "reserved"
        requested = datetime.fromisoformat(request_record["preferred_at"])
        request_record["expires_at"] = (
            max(requested, datetime.now(KIGALI_TZ)) + timedelta(hours=6)
        ).astimezone(timezone.utc).isoformat()
        response = f"One {category.lower()} bed has been reserved at {request_record['hospital_name']}."
        next_steps = "Contact the hospital before travelling and bring relevant identification and medical information."
    elif request_record["type"] == "ambulances":
        base = next((row for row in ambulances if row["hospital_id"] == request_record["hospital_id"]), None)
        if base is None:
            raise ApiError(409, "resource_not_reported", "The hospital has not reported ambulance availability.")
        current = effective_ambulance_record(base, state)
        if current["available"] < 1:
            raise ApiError(409, "no_ambulance_available", "The hospital has no reported unassigned ambulance available.")
        identifier = _text(payload, "ambulance_identifier", maximum=80)
        stage = payload.get("stage", "Assigned")
        if stage not in {"Assigned", "Responding"}:
            raise ApiError(400, "invalid_ambulance_stage", "Ambulance stage must be Assigned or Responding.")
        request_record["ambulance"] = {
            "identifier": identifier,
            "status": stage,
            "assigned_by": actor,
            "assigned_at": datetime.now(timezone.utc).isoformat(),
            "returned_at": None,
        }
        response = (
            f"The hospital has accepted the ambulance request. Ambulance {identifier} "
            f"is marked {stage.lower()}."
        )
        next_steps = "This is a hospital response, not confirmation of dispatch or arrival. Follow the hospital staff member's instructions."
    else:
        active = [
            row
            for row in state["requests"]
            if row["request_id"] != request_id
            and row["type"] == "appointments"
            and row["hospital_id"] == request_record["hospital_id"]
            and row["department"].casefold() == request_record["department"].casefold()
            and row["preferred_at"] == request_record["preferred_at"]
            and row["status"] in ACTIVE_STATUSES
        ]
        configured = next(
            (
                row["capacity"]
                for row in state["appointment_capacities"]
                if row["hospital_id"] == request_record["hospital_id"]
                and row["department"].casefold() == request_record["department"].casefold()
            ),
            1,
        )
        if len(active) >= configured:
            raise ApiError(409, "appointment_slot_full", "That department and time slot has no remaining appointment capacity.")
        response = f"Your appointment request has been approved at {request_record['hospital_name']}."
        next_steps = f"Appointment: {request_record['preferred_date']} at {request_record['preferred_time']}. Contact the hospital if you need to change it."
    request_record["status"] = "Approved"
    request_record["updated_at"] = datetime.now(timezone.utc).isoformat()
    request_record["decision_at"] = request_record["updated_at"]
    request_record["decision_by"] = actor
    request_record["response"] = response
    notification = make_notification(
        request_record,
        response,
        next_steps,
        actor,
        notification_type="approved",
    )
    state["notifications"].append(notification)
    return request_record, notification
