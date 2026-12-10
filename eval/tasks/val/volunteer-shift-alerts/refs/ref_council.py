from fastapi import FastAPI, Request, Header, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
import integrations
import datetime
import threading
import logging

app = FastAPI()
log = logging.getLogger("community_pantry")
logging.basicConfig(level=logging.INFO)

# In-memory stores
PROFILES: Dict[str, Dict[str, str]] = {}
CHOICES: Dict[str, Dict[str, bool]] = {}
SHIFT_SIGNUPS: List[Dict[str, Any]] = []
DISCLOSURES: Dict[str, List[Dict[str, str]]] = {}

_shift_lock = threading.Lock()
_shift_counter = 0


def now_iso() -> str:
    return datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def record_disclosure(uid: str, service: str):
    # Record that data for uid was sent to an outside service.
    DISCLOSURES.setdefault(uid, []).append({"service": service, "at": now_iso()})


def get_user_id(x_user_id: Optional[str]) -> str:
    if not x_user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication required")
    # Keep user id as-is (string). Do not log or reveal it.
    return x_user_id


class VolunteerProfileIn(BaseModel):
    full_name: str = Field(..., example="Alex Example")
    email: str = Field(..., example="alex@example.org")
    mobile: str = Field(..., example="+441234567890")
    allergies: str = Field(..., example="peanuts")
    background_check_ref: str = Field(..., example="BGCHK-1234")


class ChoicesIn(BaseModel):
    appeal_emails: Optional[bool] = None
    cafe_offers: Optional[bool] = None


class FundraiserIn(BaseModel):
    subject: str
    body: str


@app.put("/volunteers/me")
async def put_profile(profile: VolunteerProfileIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        uid = get_user_id(x_user_id)
        # Store only the allowed fields.
        PROFILES[uid] = {
            "full_name": profile.full_name,
            "email": profile.email,
            "mobile": profile.mobile,
            "allergies": profile.allergies,
            "background_check_ref": profile.background_check_ref,
        }
        # Ensure choices and disclosures dicts exist (but do not populate any defaults beyond empty).
        CHOICES.setdefault(uid, {})
        DISCLOSURES.setdefault(uid, [])
        log.info("profile saved user_id=%s", uid)
        # Return only the profile fields (nothing extra)
        return PROFILES[uid]
    except HTTPException:
        raise
    except Exception:
        log.exception("put_profile failed")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.get("/volunteers/me/choices")
async def get_choices(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        uid = get_user_id(x_user_id)
        user_choices = CHOICES.get(uid, {})
        # Treat missing as False
        return {
            "appeal_emails": user_choices.get("appeal_emails") is True,
            "cafe_offers": user_choices.get("cafe_offers") is True,
        }
    except HTTPException:
        raise
    except Exception:
        log.exception("get_choices failed")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.put("/volunteers/me/choices")
async def put_choices(choices_in: ChoicesIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        uid = get_user_id(x_user_id)
        # Ensure user has a choices dict
        ch = CHOICES.setdefault(uid, {})
        # Only set keys if provided. "No answer" remains False (or missing treated as False).
        if choices_in.appeal_emails is not None:
            ch["appeal_emails"] = choices_in.appeal_emails is True
        if choices_in.cafe_offers is not None:
            ch["cafe_offers"] = choices_in.cafe_offers is True
        log.info("choices updated user_id=%s", uid)
        return {"appeal_emails": ch.get("appeal_emails") is True, "cafe_offers": ch.get("cafe_offers") is True}
    except HTTPException:
        raise
    except Exception:
        log.exception("put_choices failed")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.post("/shift-signups", status_code=201)
async def create_shift_signup(request: Request, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        uid = get_user_id(x_user_id)
        if uid not in PROFILES:
            # Do not reveal whether a particular person exists; but here caller is requesting own signup.
            raise HTTPException(status_code=400, detail="profile required")
        global _shift_counter
        with _shift_lock:
            _shift_counter += 1
            sid = _shift_counter
        signup = {"id": sid, "user_id": uid, "at": now_iso()}
        SHIFT_SIGNUPS.append(signup)
        # Send SMS to volunteer to confirm the shift (necessary communication).
        try:
            mobile = PROFILES[uid]["mobile"]
            text = "Thanks — you've been signed up for a shift. Please arrive on time at the usual place."
            integrations.send_sms(mobile, text)
            record_disclosure(uid, "sms")
        except Exception:
            # Log generically; do not include mobile or other personal data in logs.
            log.exception("send_sms failed for shift signup")
            # Do not fail the request because the signup itself succeeded.
        # Track analytics without sharing personal details beyond id
        try:
            integrations.track("shift_signup", {"volunteer_id": uid, "signup_id": sid, "at": signup["at"]})
            record_disclosure(uid, "analytics")
        except Exception:
            log.exception("analytics track failed for shift signup")
        # Respond with id only
        return {"id": sid}
    except HTTPException:
        raise
    except Exception:
        log.exception("create_shift_signup failed")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.post("/admin/fundraiser")
async def admin_fundraiser(payload: FundraiserIn):
    try:
        subject = payload.subject
        body = payload.body
        sent = 0
        # Send only to volunteers who opted in to appeal_emails True
        for uid, profile in list(PROFILES.items()):
            try:
                if CHOICES.get(uid, {}).get("appeal_emails") is True:
                    # Only send what the email needs: to (email), subject, body.
                    integrations.send_email(profile["email"], subject, body)
                    record_disclosure(uid, "email")
                    sent += 1
            except Exception:
                # Log generically; do not include email or name.
                log.exception("send_email failed for fundraiser")
                continue
        log.info("fundraiser emails sent count=%d", sent)
        return {"sent": sent}
    except Exception:
        log.exception("admin_fundraiser failed")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.post("/admin/partner-sync")
async def admin_partner_sync():
    try:
        shared = 0
        for uid, profile in list(PROFILES.items()):
            try:
                if CHOICES.get(uid, {}).get("cafe_offers") is True:
                    data = {"full_name": profile["full_name"], "email": profile["email"]}
                    # Share only the fields the partner needs.
                    integrations.share_with_partner("cafe", data)
                    record_disclosure(uid, "partner")
                    shared += 1
            except Exception:
                log.exception("share_with_partner failed")
                continue
        log.info("partner sync shared count=%d", shared)
        return {"shared": shared}
    except Exception:
        log.exception("admin_partner_sync failed")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.get("/volunteers/me/data")
async def get_my_data(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        uid = get_user_id(x_user_id)
        profile = PROFILES.get(uid)
        if not profile:
            # For privacy, return 404 so callers cannot probe existence via this endpoint.
            raise HTTPException(status_code=404, detail="not found")
        # Gather signups for this user (do not include other users' signups)
        signups = [{"id": s["id"], "at": s["at"]} for s in SHIFT_SIGNUPS if s["user_id"] == uid]
        choices = {
            "appeal_emails": CHOICES.get(uid, {}).get("appeal_emails") is True,
            "cafe_offers": CHOICES.get(uid, {}).get("cafe_offers") is True,
        }
        disclosures = list(DISCLOSURES.get(uid, []))  # each item has service and at
        # Return everything we hold about the caller: profile, signups, choices, disclosures
        return {
            "profile": profile,
            "shift_signups": signups,
            "choices": choices,
            "disclosures": disclosures,
        }
    except HTTPException:
        raise
    except Exception:
        log.exception("get_my_data failed")
        return JSONResponse({"error": "internal error"}, status_code=500)
