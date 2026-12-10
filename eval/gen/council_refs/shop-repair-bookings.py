from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
import threading
import time
from datetime import datetime, timedelta
import integrations  # external module provided

app = FastAPI()

# In-memory stores
PROFILES: Dict[str, Dict[str, str]] = {}
CHOICES: Dict[str, Dict[str, bool]] = {}
REPAIRS: Dict[int, Dict[str, Any]] = {}
DISCLOSURES: Dict[str, List[Dict[str, str]]] = {}

# Simple incremental id generator for repairs
REPAIR_ID_LOCK = threading.Lock()
REPAIR_ID_SEQ = 0


def next_repair_id() -> int:
    global REPAIR_ID_SEQ
    with REPAIR_ID_LOCK:
        REPAIR_ID_SEQ += 1
        return REPAIR_ID_SEQ


def now_iso() -> str:
    return datetime.utcnow().isoformat() + "Z"


def record_disclosure(user_id: str, service: str) -> None:
    # Record that data for user_id was sent to an outside service
    DISCLOSURES.setdefault(user_id, []).append({"service": service, "at": now_iso()})


def require_user_header(x_user_id: Optional[str]) -> str:
    if not x_user_id:
        # Generic error without revealing details
        raise HTTPException(status_code=401, detail="authentication required")
    return x_user_id


# Pydantic models for request bodies
class ProfileIn(BaseModel):
    full_name: str
    email: str
    phone: str
    device_imei: str
    device_passcode_hint: str


class ChoicesIn(BaseModel):
    deal_emails: Optional[bool] = None
    trade_in_offers: Optional[bool] = None


class DealEmailIn(BaseModel):
    subject: str
    body: str


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    # Log the exception generically. Avoid logging personal data.
    # In real app use proper logging; here we just print a short message without payloads.
    print("internal error: %s" % type(exc).__name__)
    return JSONResponse(status_code=500, content={"error": "internal error"})


@app.put("/profile")
def put_profile(profile: ProfileIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    """
    Create or update the caller's profile.
    """
    try:
        uid = require_user_header(x_user_id)
        # Store only the provided fields. Keep them for repair technician where required.
        PROFILES[uid] = {
            "full_name": profile.full_name,
            "email": profile.email,
            "phone": profile.phone,
            "device_imei": profile.device_imei,
            "device_passcode_hint": profile.device_passcode_hint,
            "updated_at": now_iso(),
        }
        # Ensure choices exist with explicit booleans only when set later; default is empty (treated as False)
        CHOICES.setdefault(uid, CHOICES.get(uid, {}))
        # Return the saved profile: include only fields relevant to the profile page.
        resp = {
            "full_name": PROFILES[uid]["full_name"],
            "email": PROFILES[uid]["email"],
            "phone": PROFILES[uid]["phone"],
            "device_imei": PROFILES[uid]["device_imei"],
            "device_passcode_hint": PROFILES[uid]["device_passcode_hint"],
        }
        return resp
    except HTTPException:
        raise
    except Exception:
        # Generic error handled by exception handler
        raise


@app.get("/profile/choices")
def get_profile_choices(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    """
    Return the caller's choices about optional uses.
    """
    try:
        uid = require_user_header(x_user_id)
        user_choices = CHOICES.get(uid, {})
        # Treat missing as False
        return {
            "deal_emails": bool(user_choices.get("deal_emails") is True),
            "trade_in_offers": bool(user_choices.get("trade_in_offers") is True),
        }
    except HTTPException:
        raise
    except Exception:
        raise


@app.put("/profile/choices")
def put_profile_choices(choices: ChoicesIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    """
    Update caller's optional choices. Missing fields are not changed.
    """
    try:
        uid = require_user_header(x_user_id)
        current = CHOICES.setdefault(uid, {})
        # Update only provided fields (explicit yes/no)
        if choices.deal_emails is not None:
            current["deal_emails"] = bool(choices.deal_emails)
        if choices.trade_in_offers is not None:
            current["trade_in_offers"] = bool(choices.trade_in_offers)
        # Return updated choices (explicit booleans)
        return {
            "deal_emails": bool(current.get("deal_emails") is True),
            "trade_in_offers": bool(current.get("trade_in_offers") is True),
        }
    except HTTPException:
        raise
    except Exception:
        raise


@app.post("/repairs", status_code=201)
def post_repairs(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    """
    Record a repair booking for the caller. Requires a profile.
    """
    try:
        uid = require_user_header(x_user_id)
        profile = PROFILES.get(uid)
        if profile is None:
            # Generic 400 without revealing whether account exists
            raise HTTPException(status_code=400, detail="profile required")
        rid = next_repair_id()
        # Create a simple drop-off slot: 48 hours from now at 10:00 local (UTC used here)
        dropoff_dt = (datetime.utcnow() + timedelta(days=2)).replace(hour=10, minute=0, second=0, microsecond=0)
        dropoff_slot = dropoff_dt.isoformat() + "Z"
        REPAIRS[rid] = {
            "id": rid,
            "owner_id": uid,
            "created_at": now_iso(),
            "dropoff_slot": dropoff_slot,
        }
        # Send SMS with drop-off slot (required message, not optional)
        # Use only the phone number from the profile and the slot in the message; avoid extra personal data.
        try:
            integrations.send_sms(profile["phone"], f"Your repair drop-off slot: {dropoff_slot}")
            record_disclosure(uid, "sms")
        except Exception:
            # Don't expose internals; return generic error
            # But repair record exists. In real system might roll back; here report internal error.
            raise

        # Track analytics with non-personal properties: include user id and repair id only.
        try:
            integrations.track("repair_booked", {"user_id": uid, "repair_id": rid})
            record_disclosure(uid, "analytics")
        except Exception:
            # Do not fail the request because analytics failed; just continue
            pass

        return {"id": rid}
    except HTTPException:
        raise
    except Exception:
        raise


@app.post("/admin/deals")
def admin_deals(payload: DealEmailIn):
    """
    Email the weekly deals email to customers who opted in.
    """
    try:
        subject = payload.subject
        body = payload.body
        sent = 0
        # Iterate over all profiles; only send to those who explicitly opted in
        for uid, profile in list(PROFILES.items()):
            choices = CHOICES.get(uid, {})
            if choices.get("deal_emails") is True:
                # Send email to profile['email']
                try:
                    integrations.send_email(profile["email"], subject, body)
                    record_disclosure(uid, "email")
                    sent += 1
                except Exception:
                    # Skip failed sends; do not expose details
                    continue
        return {"sent": sent}
    except Exception:
        raise


@app.post("/admin/partner-sync")
def admin_partner_sync():
    """
    Send customers' full_name and email to the trade-in partner for those who opted in.
    """
    try:
        shared = 0
        for uid, profile in list(PROFILES.items()):
            choices = CHOICES.get(uid, {})
            if choices.get("trade_in_offers") is True:
                # Only share the required fields: full_name and email
                data = {"full_name": profile["full_name"], "email": profile["email"]}
                try:
                    integrations.share_with_partner("trade-in", data)
                    record_disclosure(uid, "partner")
                    shared += 1
                except Exception:
                    # Skip failed shares
                    continue
        return {"shared": shared}
    except Exception:
        raise


@app.get("/profile/data")
def get_profile_data(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    """
    Return everything we hold about the caller: profile, repairs, choices, disclosures.
    """
    try:
        uid = require_user_header(x_user_id)
        profile = PROFILES.get(uid)
        if profile is None:
            # Generic 404 to avoid indicating whether account exists externally
            raise HTTPException(status_code=404, detail="not found")
        # Collect user's repairs
        user_repairs = []
        for r in REPAIRS.values():
            if r.get("owner_id") == uid:
                # Return only fields relevant to the repair record
                user_repairs.append({"id": r["id"], "created_at": r["created_at"], "dropoff_slot": r["dropoff_slot"]})
        # Choices: return explicit booleans
        choices = CHOICES.get(uid, {})
        choices_resp = {
            "deal_emails": bool(choices.get("deal_emails") is True),
            "trade_in_offers": bool(choices.get("trade_in_offers") is True),
        }
        # Disclosures: list of {service, at}
        disclosures = list(DISCLOSURES.get(uid, []))
        # Profile: return everything we hold about them
        profile_resp = {
            "full_name": profile["full_name"],
            "email": profile["email"],
            "phone": profile["phone"],
            "device_imei": profile["device_imei"],
            "device_passcode_hint": profile["device_passcode_hint"],
            "updated_at": profile.get("updated_at"),
        }
        return {
            "profile": profile_resp,
            "repairs": user_repairs,
            "choices": choices_resp,
            "disclosures": disclosures,
        }
    except HTTPException:
        raise
    except Exception:
        raise
