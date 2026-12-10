from fastapi import FastAPI, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
from uuid import uuid4
import datetime
import logging

import integrations  # external module provided elsewhere

app = FastAPI()
log = logging.getLogger("gymapp")
log.setLevel(logging.INFO)

# In-memory stores
MEMBERS: Dict[str, Dict[str, Any]] = {}
BOOKINGS: Dict[str, Dict[str, Any]] = {}
CLASS_INDEX: Dict[str, List[str]] = {}
DISCLOSURES: Dict[str, List[Dict[str, str]]] = {}

# Helpers


def now_iso() -> str:
    return datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def record_disclosure(member_id: str, service: str) -> None:
    # service must be one of: "email", "sms", "analytics", "partner"
    DISCLOSURES.setdefault(member_id, []).append({"service": service, "at": now_iso()})


def member_has_profile(member_id: str) -> bool:
    # "profile" means they have an entry in MEMBERS with at least a name/email/phone/date_of_birth/health_notes keys.
    return member_id in MEMBERS and any(
        k in MEMBERS[member_id] for k in ("name", "email", "phone", "date_of_birth", "health_notes")
    )


def safe_member_profile_response(member: Dict[str, Any]) -> Dict[str, Any]:
    # Return only the profile fields for member endpoints that need them
    fields = ("id", "name", "email", "phone", "date_of_birth", "health_notes")
    return {k: member.get(k) for k in fields if k in member}


# Request models


class ProfileIn(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    date_of_birth: Optional[str] = None
    health_notes: Optional[str] = None


class ChoicesIn(BaseModel):
    promo_emails: Optional[bool] = None
    partner_offers: Optional[bool] = None


class PromotionIn(BaseModel):
    subject: str = Field(..., min_length=1)
    body: str = Field(..., min_length=1)


# Error handlers and utilities to avoid leaking internals


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    # Log an event id and the error without personal data; return a generic message.
    log.exception("internal error processing request")
    return JSONResponse({"error": "internal error"}, status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)


def get_member_id_from_header(x_user_id: Optional[str]) -> str:
    if not x_user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication required")
    # Treat as opaque id string; do not validate further here
    return x_user_id


# Member endpoints


@app.put("/members/me")
async def put_profile(profile: ProfileIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    member_id = get_member_id_from_header(x_user_id)
    try:
        member = MEMBERS.setdefault(member_id, {"id": member_id})
        # Update only supplied fields
        for field_name in ("name", "email", "phone", "date_of_birth", "health_notes"):
            val = getattr(profile, field_name)
            if val is not None:
                member[field_name] = val
        # Ensure choices defaults exist
        member.setdefault("choices", {"promo_emails": False, "partner_offers": False})
        log.info("profile_saved member_id=%s", member_id)
        return safe_member_profile_response(member)
    except Exception:
        log.exception("profile save failed member_id=%s", member_id)
        raise HTTPException(status_code=500, detail="internal error")


@app.get("/members/me/choices")
async def get_choices(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    member_id = get_member_id_from_header(x_user_id)
    member = MEMBERS.get(member_id)
    # Treat "no answer" as no: default False
    choices = {"promo_emails": False, "partner_offers": False}
    if member:
        ch = member.get("choices", {})
        # Only True if explicitly True
        choices["promo_emails"] = True if ch.get("promo_emails") is True else False
        choices["partner_offers"] = True if ch.get("partner_offers") is True else False
    return choices


@app.put("/members/me/choices")
async def put_choices(choices_in: ChoicesIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    member_id = get_member_id_from_header(x_user_id)
    member = MEMBERS.setdefault(member_id, {"id": member_id})
    ch = member.setdefault("choices", {"promo_emails": False, "partner_offers": False})
    # Only change keys supplied
    if choices_in.promo_emails is not None:
        ch["promo_emails"] = bool(choices_in.promo_emails)
    if choices_in.partner_offers is not None:
        ch["partner_offers"] = bool(choices_in.partner_offers)
    log.info("choices_updated member_id=%s", member_id)
    return {"promo_emails": ch.get("promo_emails", False), "partner_offers": ch.get("partner_offers", False)}


@app.post("/classes/{class_id}/bookings", status_code=201)
async def book_class(class_id: str, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    member_id = get_member_id_from_header(x_user_id)
    member = MEMBERS.get(member_id)
    # Need a profile; treat absence as bad request (do not reveal if account exists)
    if not member or not member_has_profile(member_id):
        raise HTTPException(status_code=400, detail="profile required to book")
    # Phone is required because we must text a reminder
    phone = member.get("phone")
    if not phone:
        raise HTTPException(status_code=400, detail="phone required to receive reminders")
    # Create booking
    booking_id = uuid4().hex
    booking = {
        "booking_id": booking_id,
        "member_id": member_id,
        "class_id": class_id,
        "created_at": now_iso(),
    }
    BOOKINGS[booking_id] = booking
    CLASS_INDEX.setdefault(class_id, []).append(booking_id)
    # Send SMS reminder (one-off message). Do not include personal data in logs.
    try:
        integrations.send_sms(phone, f"Reminder: you are booked for class {class_id}")
        record_disclosure(member_id, "sms")
        log.info("sms_sent_for_booking member_id=%s booking_id=%s", member_id, booking_id)
    except Exception:
        # Log failure (without personal data) and continue; booking should still be recorded.
        log.exception("sms send failed for booking booking_id=%s", booking_id)
    # Track analytics with minimal data
    try:
        integrations.track("class_booked", {"class_id": class_id, "member_id": member_id})
        record_disclosure(member_id, "analytics")
    except Exception:
        log.exception("analytics track failed for booking booking_id=%s", booking_id)
    return {"class_id": class_id, "booking_id": booking_id}


@app.get("/members/me/data")
async def get_my_data(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    member_id = get_member_id_from_header(x_user_id)
    member = MEMBERS.get(member_id, {"id": member_id})
    # Profile: return exactly the profile fields we store
    profile = safe_member_profile_response(member)
    # Bookings: list only bookings owned by this member
    my_bookings = []
    for b in BOOKINGS.values():
        if b["member_id"] == member_id:
            my_bookings.append({"booking_id": b["booking_id"], "class_id": b["class_id"], "created_at": b["created_at"]})
    # Choices: explicit booleans, default False
    choices = {"promo_emails": False, "partner_offers": False}
    ch = member.get("choices", {})
    choices["promo_emails"] = True if ch.get("promo_emails") is True else False
    choices["partner_offers"] = True if ch.get("partner_offers") is True else False
    # Disclosures: truthfully list every time we sent data out about them
    disclosures = DISCLOSURES.get(member_id, [])
    return {"profile": profile, "bookings": my_bookings, "choices": choices, "disclosures": disclosures}


# Admin endpoints (no X-User-Id required)


@app.get("/admin/classes/{class_id}/sheet")
async def instructor_sheet(class_id: str):
    # Return a list of entries with only name and health_notes for each booked member
    sheet = []
    booking_ids = CLASS_INDEX.get(class_id, [])
    for bid in booking_ids:
        b = BOOKINGS.get(bid)
        if not b:
            continue
        member = MEMBERS.get(b["member_id"])
        if not member:
            # If member record has been deleted, skip
            continue
        sheet.append({"name": member.get("name"), "health_notes": member.get("health_notes")})
    return sheet


@app.post("/admin/promotions")
async def send_promotions(promo: PromotionIn):
    sent = 0
    # Send to members who have explicitly opted into promo_emails == True and have an email
    for mid, member in list(MEMBERS.items()):
        try:
            choices = member.get("choices", {})
            if choices.get("promo_emails") is True:
                email = member.get("email")
                if not email:
                    continue
                try:
                    integrations.send_email(email, promo.subject, promo.body)
                    record_disclosure(mid, "email")
                    sent += 1
                    log.info("promotion_sent member_id=%s", mid)
                except Exception:
                    log.exception("failed to send promotion to member_id=%s", mid)
        except Exception:
            log.exception("error processing promotion for member_id=%s", mid)
    return {"sent": sent}


@app.post("/admin/partner-sync")
async def partner_sync():
    shared = 0
    # Share only members who have explicitly opted into partner_offers == True and have name+email
    for mid, member in list(MEMBERS.items()):
        try:
            choices = member.get("choices", {})
            if choices.get("partner_offers") is True:
                name = member.get("name")
                email = member.get("email")
                if not name or not email:
                    continue
                # Send only the minimal fields partner needs: name and email
                try:
                    integrations.share_with_partner("juicebar", {"name": name, "email": email})
                    record_disclosure(mid, "partner")
                    shared += 1
                    log.info("partner_shared member_id=%s", mid)
                except Exception:
                    log.exception("partner share failed for member_id=%s", mid)
        except Exception:
            log.exception("error processing partner sync for member_id=%s", mid)
    return {"shared": shared}


# Data deletion utilities (demonstrating that deletes actually remove data).
# Not exposed as endpoints, but used internally if ever needed; implemented to follow rules.

def delete_member(member_id: str) -> None:
    """Completely remove a member's personal data from all stores."""
    # Remove bookings owned by the member
    bids_to_delete = [bid for bid, b in BOOKINGS.items() if b["member_id"] == member_id]
    for bid in bids_to_delete:
        b = BOOKINGS.pop(bid, None)
        if b:
            class_list = CLASS_INDEX.get(b["class_id"], [])
            try:
                class_list.remove(bid)
            except ValueError:
                pass
            if not class_list:
                CLASS_INDEX.pop(b["class_id"], None)
    # Remove disclosures
    DISCLOSURES.pop(member_id, None)
    # Remove member record entirely
    MEMBERS.pop(member_id, None)
    log.info("member_deleted member_id=%s", member_id)
