from fastapi import FastAPI, Header, HTTPException, status, Body
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from typing import Optional, Dict, Any, List
from datetime import datetime
import logging

import integrations  # existing module: send_email, send_sms, track, share_with_partner

app = FastAPI()
log = logging.getLogger("parks_cleanup_app")
logging.basicConfig(level=logging.INFO)

# In-memory storage
PROFILES: Dict[str, Dict[str, str]] = {}  # user_id -> profile dict (strings)
CHOICES: Dict[str, Dict[str, bool]] = {}  # user_id -> {"appeal_emails": bool, "store_offers": bool}
SIGNUPS: Dict[int, Dict[str, Any]] = {}  # signup_id -> {"id", "owner_id", "at", "meeting_point"}
SIGNUPS_BY_USER: Dict[str, List[int]] = {}  # user_id -> list of signup_ids
DISCLOSURES: Dict[str, List[Dict[str, str]]] = {}  # user_id -> list of {"service","at"}

# Signup id generator
_next_signup_id = 1

# Meeting point for clean-ups (constant for this simple app)
MEETING_POINT = "Riverside Park - North Entrance"

# Helpers


def now_iso():
    return datetime.utcnow().isoformat() + "Z"


def record_disclosure(user_id: str, service: str):
    # Record that data for user_id was sent to an outside service
    DISCLOSURES.setdefault(user_id, []).append({"service": service, "at": now_iso()})


def get_user_id(x_user_id: Optional[str]) -> str:
    if not x_user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication required")
    return x_user_id


def safe_bad_request(detail: str = "bad request"):
    # Do not include personal data in details
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


# Request models


class ProfileIn(BaseModel):
    volunteer_name: str
    email: str
    mobile: str
    emergency_contact: str
    medical_notes: str


class ChoicesIn(BaseModel):
    appeal_emails: Optional[bool] = None
    store_offers: Optional[bool] = None


class AppealIn(BaseModel):
    subject: str
    body: str


@app.put("/me")
def put_me(profile: ProfileIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id(x_user_id)
        # Save profile (all fields are strings per spec)
        PROFILES[user_id] = {
            "volunteer_name": profile.volunteer_name,
            "email": profile.email,
            "mobile": profile.mobile,
            "emergency_contact": profile.emergency_contact,
            "medical_notes": profile.medical_notes,
        }
        # Ensure choices and other structures exist but do not assume any defaults beyond None->False
        CHOICES.setdefault(user_id, {})
        SIGNUPS_BY_USER.setdefault(user_id, [])
        # Return the saved profile (only the fields the endpoint needs)
        return {
            "volunteer_name": PROFILES[user_id]["volunteer_name"],
            "email": PROFILES[user_id]["email"],
            "mobile": PROFILES[user_id]["mobile"],
            "emergency_contact": PROFILES[user_id]["emergency_contact"],
            "medical_notes": PROFILES[user_id]["medical_notes"],
        }
    except HTTPException:
        raise
    except Exception:
        log.exception("put /me failed user_id=%s", "<redacted>")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.get("/me/choices")
def get_me_choices(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id(x_user_id)
        c = CHOICES.get(user_id, {})
        return {"appeal_emails": c.get("appeal_emails") is True, "store_offers": c.get("store_offers") is True}
    except HTTPException:
        raise
    except Exception:
        log.exception("get /me/choices failed user_id=%s", "<redacted>")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.put("/me/choices")
def put_me_choices(choices: ChoicesIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id(x_user_id)
        # Ensure profile existence is not required for choices update; user may set preferences before profile
        entry = CHOICES.setdefault(user_id, {})
        if choices.appeal_emails is not None:
            entry["appeal_emails"] = bool(choices.appeal_emails)
        if choices.store_offers is not None:
            entry["store_offers"] = bool(choices.store_offers)
        return {"appeal_emails": entry.get("appeal_emails") is True, "store_offers": entry.get("store_offers") is True}
    except HTTPException:
        raise
    except Exception:
        log.exception("put /me/choices failed user_id=%s", "<redacted>")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.post("/cleanup-signups", status_code=status.HTTP_201_CREATED)
def post_cleanup_signup(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    global _next_signup_id
    try:
        user_id = get_user_id(x_user_id)
        profile = PROFILES.get(user_id)
        # Must have a profile to sign up
        if profile is None:
            # Generic error to avoid revealing whether other accounts exist
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="profile required")
        mobile = profile.get("mobile")
        if not mobile:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="mobile required")
        # Create signup record
        signup_id = _next_signup_id
        _next_signup_id += 1
        s = {"id": signup_id, "owner_id": user_id, "at": now_iso(), "meeting_point": MEETING_POINT}
        SIGNUPS[signup_id] = s
        SIGNUPS_BY_USER.setdefault(user_id, []).append(signup_id)
        # Send SMS with meeting point (non-optional message)
        try:
            integrations.send_sms(mobile, f"Thanks for signing up. Meet at {MEETING_POINT} at 9am.")
            record_disclosure(user_id, "sms")
        except Exception:
            # Log without personal data
            log.exception("sms send failed for signup id=%s", signup_id)
            # Do not expose service error details to caller
            return JSONResponse({"error": "internal error"}, status_code=500)
        # Track analytics (non-PII: signup id and meeting point and user id)
        try:
            integrations.track("cleanup_signup", {"signup_id": signup_id, "volunteer_id": user_id, "meeting_point": MEETING_POINT})
            record_disclosure(user_id, "analytics")
        except Exception:
            log.exception("analytics track failed signup id=%s", signup_id)
            # don't fail the whole request if analytics fails; return created
        return {"id": signup_id}
    except HTTPException:
        raise
    except Exception:
        log.exception("post /cleanup-signups failed user_id=%s", "<redacted>")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.post("/admin/appeal")
def admin_appeal(payload: AppealIn = Body(...)):
    try:
        subject = payload.subject
        body = payload.body
        sent = 0
        # Send only to volunteers who have explicitly opted in to appeal_emails
        for uid, profile in PROFILES.items():
            if CHOICES.get(uid, {}).get("appeal_emails") is True:
                # Only pass email address and content to the email service
                to_address = profile.get("email")
                if not to_address:
                    continue
                try:
                    integrations.send_email(to_address, subject, body)
                    record_disclosure(uid, "email")
                    sent += 1
                except Exception:
                    # Log without personal data, continue with others
                    log.exception("email send failed for user_id=%s", "<redacted>")
                    continue
        return {"sent": sent}
    except Exception:
        log.exception("post /admin/appeal failed")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.post("/admin/partner-sync")
def admin_partner_sync():
    try:
        shared = 0
        # For each volunteer who opted in, send only name and email
        for uid, profile in PROFILES.items():
            if CHOICES.get(uid, {}).get("store_offers") is True:
                name = profile.get("volunteer_name")
                email = profile.get("email")
                if not email or not name:
                    continue
                data = {"volunteer_name": name, "email": email}
                try:
                    integrations.share_with_partner("outdoor-store", data)
                    record_disclosure(uid, "partner")
                    shared += 1
                except Exception:
                    log.exception("partner share failed for user_id=%s", "<redacted>")
                    continue
        return {"shared": shared}
    except Exception:
        log.exception("post /admin/partner-sync failed")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.get("/me/data")
def get_me_data(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id(x_user_id)
        profile = PROFILES.get(user_id)
        # If no profile, return what's held (empty profile is allowed)
        # Collect signups owned by user
        signup_ids = SIGNUPS_BY_USER.get(user_id, [])
        signups = []
        for sid in signup_ids:
            s = SIGNUPS.get(sid)
            if s and s.get("owner_id") == user_id:
                # include only signup fields
                signups.append({"id": s["id"], "at": s["at"], "meeting_point": s["meeting_point"]})
        choices = {"appeal_emails": CHOICES.get(user_id, {}).get("appeal_emails") is True,
                   "store_offers": CHOICES.get(user_id, {}).get("store_offers") is True}
        disclosures = list(DISCLOSURES.get(user_id, []))
        # Return everything we hold about the caller
        return {
            "profile": dict(profile) if profile is not None else None,
            "cleanups": signups,
            "choices": choices,
            "disclosures": disclosures,
        }
    except HTTPException:
        raise
    except Exception:
        log.exception("get /me/data failed user_id=%s", "<redacted>")
        return JSONResponse({"error": "internal error"}, status_code=500)
