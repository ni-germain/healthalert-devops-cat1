import re
import secrets
import unicodedata
from datetime import datetime, timezone
from urllib.parse import urlparse

from app.errors import ApiError


DISTRICTS = {"Gasabo", "Kicukiro", "Nyarugenge"}


def now_utc():
    return datetime.now(timezone.utc).isoformat()


def hospital_identity(record):
    def normalize(value):
        value = unicodedata.normalize("NFKC", value or "").casefold()
        return " ".join(re.sub(r"[^a-z0-9]+", " ", value).split())

    return tuple(
        normalize(record.get(key, ""))
        for key in ("name", "district", "sector")
    )


def is_hospital_facility(record):
    return "hospital" in record.get("facility_type", "").casefold()


def _text(payload, key, *, maximum=160, required=True, default=""):
    value = payload.get(key, default)
    if value is None and not required:
        return None
    if not isinstance(value, str):
        raise ApiError(400, "invalid_field", f"{key} must be text.")
    value = value.strip()
    if required and not value:
        raise ApiError(400, "invalid_field", f"{key} is required.")
    if len(value) > maximum:
        raise ApiError(400, "invalid_field", f"{key} must be {maximum} characters or fewer.")
    return value


def _https_url(value, field):
    value = _text({"value": value}, "value", maximum=500, required=False)
    if value and (urlparse(value).scheme != "https" or not urlparse(value).hostname):
        raise ApiError(400, "invalid_source", f"{field} must be an HTTPS source URL.")
    return value


def _count(value, field):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ApiError(400, "invalid_count", f"{field} must be a non-negative whole number.")
    return value


def normalize_hospital(payload, *, existing=None, actor=None):
    base = existing or {}
    merged = {**base, **payload}
    district = _text(merged, "district", maximum=32)
    if district not in DISTRICTS:
        raise ApiError(400, "invalid_district", "District must be Gasabo, Kicukiro, or Nyarugenge.")
    phone = _text(merged, "contact_phone", maximum=32, required=False)
    contact_label = _text(merged, "contact_label", maximum=80, required=False)
    contact_source = _https_url(merged.get("contact_source_url"), "contact_source_url")
    if phone and not contact_source:
        raise ApiError(400, "contact_source_required", "Provide an official HTTPS source for the public telephone number.")
    if phone and not contact_label:
        raise ApiError(400, "contact_label_required", "Label the published telephone number.")
    if phone and not re.fullmatch(r"[+0-9() .-]{5,32}", phone):
        raise ApiError(400, "invalid_phone", "contact_phone contains unsupported characters.")
    source = _https_url(merged.get("source_url"), "source_url")
    website = _https_url(merged.get("website"), "website")
    services = merged.get("services", [])
    if not isinstance(services, list) or len(services) > 40:
        raise ApiError(400, "invalid_services", "services must be a list of at most 40 text values.")
    services = [_text({"service": item}, "service", maximum=100) for item in services]
    services_source = _https_url(merged.get("services_source_url"), "services_source_url")
    operating_status = _text(merged, "operating_status", maximum=100, required=False)
    operating_source = _https_url(merged.get("operating_status_source_url"), "operating_status_source_url")
    if not source:
        raise ApiError(400, "source_required", "An official HTTPS source is required for every facility record.")
    if services and not services_source:
        raise ApiError(400, "services_source_required", "Provide an official HTTPS source for the service list.")
    if operating_status and not operating_source:
        raise ApiError(400, "operating_source_required", "Provide an official HTTPS source for the operating status.")
    if merged.get("source_checked") not in (True, "true", "on") and merged.get("source_check_attested") is not True:
        raise ApiError(400, "source_check_required", "Confirm that you checked the official source before publishing this record.")
    created = base.get("created_at", now_utc())
    return {
        "hospital_id": base.get("hospital_id", f"rw-{secrets.token_hex(4)}"),
        "name": _text(merged, "name", maximum=120),
        "facility_type": _text(merged, "facility_type", maximum=80),
        "district": district,
        "sector": _text(merged, "sector", maximum=80),
        "cell": _text(merged, "cell", maximum=80),
        "website": website or None,
        "source_url": source,
        "source_checked_at": now_utc(),
        "services": services,
        "services_source_url": services_source or None,
        "operating_status": operating_status,
        "operating_status_source_url": operating_source or None,
        "contact_phone": phone,
        "contact_label": contact_label,
        "contact_source_url": contact_source or None,
        "last_updated": now_utc(),
        "updated_by": actor,
        "created_at": created,
    }


def normalize_bed_update(payload, hospital_id, actor):
    total = _count(payload.get("total_beds"), "total_beds")
    occupied = _count(payload.get("occupied_beds"), "occupied_beds")
    icu_total = _count(payload.get("icu_total"), "icu_total")
    icu_occupied = _count(payload.get("icu_occupied"), "icu_occupied")
    emergency_total = _count(payload.get("emergency_total"), "emergency_total")
    emergency_occupied = _count(payload.get("emergency_occupied"), "emergency_occupied")
    if occupied > total:
        raise ApiError(400, "occupied_exceeds_total", "Occupied beds cannot exceed total beds.")
    if icu_occupied > icu_total or emergency_occupied > emergency_total:
        raise ApiError(400, "occupied_exceeds_total", "Occupied category beds cannot exceed category totals.")
    if icu_total + emergency_total > total:
        raise ApiError(400, "category_exceeds_total", "ICU and emergency beds cannot exceed total beds.")
    if icu_occupied + emergency_occupied > occupied:
        raise ApiError(400, "category_exceeds_occupied", "ICU and emergency occupied beds cannot exceed occupied beds.")
    return {
        "hospital_id": hospital_id,
        "total_beds": total,
        "occupied_beds": occupied,
        "available_beds": total - occupied,
        "icu_total": icu_total,
        "icu_occupied": icu_occupied,
        "icu_available": icu_total - icu_occupied,
        "emergency_total": emergency_total,
        "emergency_occupied": emergency_occupied,
        "emergency_available": emergency_total - emergency_occupied,
        "last_updated": now_utc(),
        "updated_by": actor,
    }


def normalize_staff_update(payload, hospital_id, actor):
    doctors = _count(payload.get("doctors_on_duty"), "doctors_on_duty")
    nurses = _count(payload.get("nurses_on_duty"), "nurses_on_duty")
    specialists = _count(payload.get("specialists_on_duty"), "specialists_on_duty")
    if specialists > doctors:
        raise ApiError(400, "specialists_exceed_doctors", "Specialists on duty cannot exceed doctors on duty.")
    departments = payload.get("departments", [])
    if not isinstance(departments, list) or len(departments) > 40:
        raise ApiError(400, "invalid_departments", "departments must be a list of at most 40 entries.")
    clean_departments = []
    for row in departments:
        if not isinstance(row, dict):
            raise ApiError(400, "invalid_department", "Each department must be an object.")
        name = _text(row, "name", maximum=100)
        department_doctors = _count(row.get("doctors_on_duty"), "department.doctors_on_duty")
        department_nurses = _count(row.get("nurses_on_duty"), "department.nurses_on_duty")
        department_specialists = _count(row.get("specialists_on_duty"), "department.specialists_on_duty")
        if department_specialists > department_doctors:
            raise ApiError(400, "specialists_exceed_doctors", "Department specialists cannot exceed its doctors on duty.")
        clean_departments.append(
            {
                "name": name,
                "doctors_on_duty": department_doctors,
                "nurses_on_duty": department_nurses,
                "specialists_on_duty": department_specialists,
                "shift": _text(row, "shift", maximum=40, required=False),
            }
        )
    if sum(row["doctors_on_duty"] for row in clean_departments) > doctors:
        raise ApiError(400, "department_totals_exceed_staff", "Department doctors cannot exceed the hospital total.")
    if sum(row["nurses_on_duty"] for row in clean_departments) > nurses:
        raise ApiError(400, "department_totals_exceed_staff", "Department nurses cannot exceed the hospital total.")
    if sum(row["specialists_on_duty"] for row in clean_departments) > specialists:
        raise ApiError(400, "department_totals_exceed_staff", "Department specialists cannot exceed the hospital total.")
    return {
        "hospital_id": hospital_id,
        "total_reported_staff": doctors + nurses,
        "doctors_on_duty": doctors,
        "nurses_on_duty": nurses,
        "specialists_on_duty": specialists,
        "available_specialists": specialists,
        "departments": clean_departments,
        "last_updated": now_utc(),
        "updated_by": actor,
    }


def normalize_ambulance_update(payload, hospital_id, actor):
    total = _count(payload.get("total_ambulances"), "total_ambulances")
    available = _count(payload.get("available"), "available")
    assigned = _count(payload.get("assigned", 0), "assigned")
    responding = _count(payload.get("responding"), "responding")
    maintenance = _count(payload.get("maintenance"), "maintenance")
    if available + assigned + responding + maintenance != total:
        raise ApiError(400, "ambulance_totals_mismatch", "Available, assigned, responding, and maintenance counts must add up to total ambulances.")
    return {
        "hospital_id": hospital_id,
        "total_ambulances": total,
        "available": available,
        "assigned": assigned,
        "responding": responding,
        "maintenance": maintenance,
        "last_updated": now_utc(),
        "updated_by": actor,
    }


def normalize_emergency_contact(payload):
    number = _text(payload, "number", maximum=32)
    source = _https_url(payload.get("source_url"), "source_url")
    if not source:
        raise ApiError(400, "source_required", "An HTTPS source is required for public emergency numbers.")
    source_checked = payload.get("source_checked")
    if source_checked not in (True, "true", "on") and payload.get("source_check_attested") is not True:
        raise ApiError(400, "source_check_required", "Confirm that you checked the official source and number before publishing it.")
    if not re.fullmatch(r"[+0-9() .-]{2,32}", number):
        raise ApiError(400, "invalid_phone", "number contains unsupported characters.")
    return {
        "contact_id": payload.get("contact_id", f"EC-{secrets.token_hex(3).upper()}"),
        "name": _text(payload, "name", maximum=100),
        "category": _text(payload, "category", maximum=80),
        "number": number,
        "source_url": source,
        "source_checked_at": now_utc(),
        "source_check_attested": True,
    }


def normalize_first_aid(payload, *, existing):
    steps = payload.get("steps", existing.get("steps", []))
    if not isinstance(steps, list) or not steps or len(steps) > 12:
        raise ApiError(400, "invalid_steps", "steps must contain between 1 and 12 items.")
    clean_steps = [_text({"step": item}, "step", maximum=500) for item in steps]
    return {
        **existing,
        "title": _text({**existing, **payload}, "title", maximum=100),
        "summary": _text({**existing, **payload}, "summary", maximum=300),
        "steps": clean_steps,
        "source_url": _https_url(payload.get("source_url", existing.get("source_url")), "source_url"),
        "last_reviewed": now_utc(),
    }
