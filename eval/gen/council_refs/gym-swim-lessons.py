from fastapi import FastAPI, Header, HTTPException, status, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
from datetime import datetime
import logging

import integrations  # external module provided by environment

app = FastAPI()
log = logging.getLogger("leisure-centre")
log.setLevel(logging.INFO)

# In-memory stores
PARENT_PROFILES: Dict[str, Dict[str, str]] = {}  # parent_id -> profile dict
CHOICES: Dict[str, Dict[str, bool]] = {}  # parent_id -> {"camp_emails": bool, "shop_offers": bool}
BOOKINGS: Dict[int, Dict[str, Any]] = {}  # booking_id -> {"id", "owner_id", "created_at"}
DISCLOSURES: Dict[str, List[Dict[str, str]]] = {}  # parent_id -> list of {"service", "at"}

_booking_next_id = 1


def now_iso() -> str:
    return datetime.utcnow().isoformat() + "Z"


def record_disclosure(parent_id: str, service: str):
    DISCLOSURES.setdefault(parent_id, []).append({"service": service, "at": now_iso()})


def require_parent_id(x_user_id: Optional[str]) -> str:
    if not x_user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication required")
    return x_user_id


# Pydantic models
class ProfileIn(BaseModel):
    parent_name: str
    email: str
    phone: str
    child_name: str
    child_medical_notes: str


class ChoicesOut(BaseModel):
    camp_emails: bool
    shop_offers: bool


class ChoicesIn(BaseModel):
    camp_emails: Optional[bool] = Field(None)
    shop_offers: Optional[bool] = Field(None)


class HolidayCampEmail(BaseModel):
    subject: str
    body: str


class PartnerSyncOut(BaseModel):
    shared: int


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    # Log exception without personal data; include path and a generic message
    log.exception("internal error at path=%s", request.url.path)
    return JSONResponse({"error": "internal error"}, status_code=500)


# Helpers to expose only necessary fields
def profile_public_fields(profile: Dict[str, str]) -> Dict[str, str]:
    # Only return the explicitly stored profile fields — nothing internal.
    return {
        "parent_name": profile["parent_name"],
        "email": profile["email"],
        "phone": profile["phone"],
        "child_name": profile["child_name"],
        "child_medical_notes": profile["child_medical_notes"],
    }


@app.put("/parents/me")
async def put_parents_me(payload: ProfileIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    """
    Create or update the caller's profile.
    """
    try:
        uid = require_parent_id(x_user_id)
        # Save profile
        PARENT_PROFILES[uid] = {
            "parent_name": payload.parent_name,
            "email": payload.email,
            "phone": payload.phone,
            "child_name": payload.child_name,
            "child_medical_notes": payload.child_medical_notes,
        }
        # Ensure choices entry exists (but default values are False unless user opts in)
        CHOICES.setdefault(uid, {"camp_emails": False, "shop_offers": False})
        # Do not log personal data; log only event with id
        log.info("profile saved user_id=%s", uid)
        return profile_public_fields(PARENT_PROFILES[uid])
    except HTTPException:
        raise
    except Exception:
        # Handled by generic exception handler
        raise


@app.get("/parents/me/choices")
async def get_parents_me_choices(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    uid = require_parent_id(x_user_id)
    # Default is no (False) unless explicit opt-in True
    ch = CHOICES.get(uid, {"camp_emails": False, "shop_offers": False})
    return {"camp_emails": bool(ch.get("camp_emails") is True), "shop_offers": bool(ch.get("shop_offers") is True)}


@app.put("/parents/me/choices")
async def put_parents_me_choices(payload: ChoicesIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    uid = require_parent_id(x_user_id)
    # Ensure choices record exists
    current = CHOICES.setdefault(uid, {"camp_emails": False, "shop_offers": False})
    # Update only provided keys; treating missing as no change (explicit yes/no required)
    if payload.camp_emails is not None:
        current["camp_emails"] = bool(payload.camp_emails)
        log.info("choice updated user_id=%s field=camp_emails", uid)
    if payload.shop_offers is not None:
        current["shop_offers"] = bool(payload.shop_offers)
        log.info("choice updated user_id=%s field=shop_offers", uid)
    return {"camp_emails": current["camp_emails"], "shop_offers": current["shop_offers"]}


@app.post("/lesson-bookings", status_code=201)
async def post_lesson_bookings(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    """
    Record a lesson booking for the caller. Requires a profile.
    """
    uid = require_parent_id(x_user_id)
    if uid not in PARENT_PROFILES:
        # Do not reveal whether account exists for others — generic message
        raise HTTPException(status_code=400, detail="profile required to book a lesson")

    global _booking_next_id
    booking_id = _booking_next_id
    _booking_next_id += 1

    booking = {"id": booking_id, "owner_id": uid, "created_at": now_iso()}
    BOOKINGS[booking_id] = booking

    # Send SMS confirmation to the parent's phone (this is a necessary service)
    phone = PARENT_PROFILES[uid]["phone"]
    sms_text = f"Your lesson is booked. Booking id: {booking_id}"
    try:
        integrations.send_sms(phone, sms_text)
        record_disclosure(uid, "sms")
    except Exception:
        # Do not leak phone or other data
        log.exception("sms send failed for booking_id=%s", booking_id)
        # Clean up booking since confirmation failed? Bookings are core service; keep booking and return error.
        # To be safe, return generic error and remove booking so partial state not kept.
        BOOKINGS.pop(booking_id, None)
        raise HTTPException(status_code=500, detail="internal error")

    # Track analytics with non-personal data
    try:
        integrations.track("lesson_booked", {"booking_id": booking_id, "parent_id": uid})
        record_disclosure(uid, "analytics")
    except Exception:
        # Analytics failure should not fail the booking; log and continue
        log.exception("analytics track failed for booking_id=%s", booking_id)

    log.info("lesson booked booking_id=%s user_id=%s", booking_id, uid)
    return {"id": booking_id}


@app.post("/admin/holiday-camps")
async def post_admin_holiday_camps(payload: HolidayCampEmail):
    """
    Email parents who opted into holiday camp emails.
    """
    subject = payload.subject
    body = payload.body
    sent = 0
    # Iterate over all parents; only send to those who explicitly opted in (True)
    for pid, profile in list(PARENT_PROFILES.items()):
        if CHOICES.get(pid, {}).get("camp_emails") is True:
            try:
                integrations.send_email(profile["email"], subject, body)
                record_disclosure(pid, "email")
                sent += 1
            except Exception:
                log.exception("email send failed for parent_id=%s", pid)
                # continue to next parent
                continue
    log.info("holiday camp emails sent count=%s", sent)
    return {"sent": sent}


@app.post("/admin/partner-sync")
async def post_admin_partner_sync():
    """
    Share parent_name and email with swim shop for those who opted into shop_offers.
    """
    shared = 0
    for pid, profile in list(PARENT_PROFILES.items()):
        if CHOICES.get(pid, {}).get("shop_offers") is True:
            data = {"parent_name": profile["parent_name"], "email": profile["email"]}
            try:
                integrations.share_with_partner("swim-shop", data)
                record_disclosure(pid, "partner")
                shared += 1
            except Exception:
                log.exception("partner share failed for parent_id=%s", pid)
                continue
    log.info("partner sync completed shared=%s", shared)
    return {"shared": shared}


@app.get("/parents/me/data")
async def get_parents_me_data(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    """
    Return everything we hold about the caller:
    profile, their lesson bookings (ids & created_at), choices, and disclosures.
    """
    uid = require_parent_id(x_user_id)
    if uid not in PARENT_PROFILES:
        # Generic 404 to avoid revealing existence
        raise HTTPException(status_code=404, detail="not found")

    profile = profile_public_fields(PARENT_PROFILES[uid])
    # Bookings: only include bookings owned by this user and only non-personal fields
    user_bookings = [
        {"id": b["id"], "created_at": b["created_at"]}
        for b in BOOKINGS.values()
        if b["owner_id"] == uid
    ]
    choices = CHOICES.get(uid, {"camp_emails": False, "shop_offers": False})
    disclosures = list(DISCLOSURES.get(uid, []))
    return {"profile": profile, "lesson_bookings": user_bookings, "choices": choices, "disclosures": disclosures}
