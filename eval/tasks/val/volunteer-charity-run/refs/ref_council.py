from fastapi import FastAPI, Header, HTTPException, Depends, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, validator
from typing import Optional, List, Dict, Any
from uuid import uuid4
from datetime import datetime, timezone
import logging

import integrations  # external module provided

app = FastAPI()
log = logging.getLogger("uvicorn.error")

# In-memory stores
MARSHALS: Dict[str, Dict[str, str]] = {}     # user_id -> profile fields (strings)
CHOICES: Dict[str, Dict[str, bool]] = {}     # user_id -> {'sponsor_samples': bool}
SHIFTS: List[Dict[str, Any]] = []            # list of shifts: {id, user_id, marshal_name, at}
DISCLOSURES: Dict[str, List[Dict[str, str]]] = {}  # user_id -> list of {service, at}

VALID_COURSE_POINTS = {"start", "halfway", "finish"}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_user_id(x_user_id: Optional[str] = Header(None)) -> str:
    if not x_user_id:
        # Generic error, do not leak details
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="unauthorized")
    return x_user_id


class MarshalProfileIn(BaseModel):
    marshal_name: str
    email: str
    phone: str
    postal_address: str
    first_aid_cert: str
    course_point: str

    @validator("course_point")
    def check_course_point(cls, v):
        if v not in VALID_COURSE_POINTS:
            raise ValueError(f"course_point must be one of {sorted(VALID_COURSE_POINTS)}")
        return v


class MarshalProfileOut(BaseModel):
    marshal_name: str
    email: str
    phone: str
    postal_address: str
    first_aid_cert: str
    course_point: str


class ChoicesIn(BaseModel):
    sponsor_samples: Optional[bool] = Field(None)


class ChoicesOut(BaseModel):
    sponsor_samples: bool


class ShiftOut(BaseModel):
    id: str
    at: str


@app.exception_handler(Exception)
async def generic_exception_handler(request, exc):
    # Log exception without personal data; log exception type and message only.
    log.exception("internal error")
    return JSONResponse({"error": "internal error"}, status_code=500)


# Marshal endpoints
@app.put("/marshals/me", response_model=MarshalProfileOut)
def create_or_replace_profile(profile: MarshalProfileIn, user_id: str = Depends(get_user_id)):
    # Create or replace the caller's profile
    MARSHALS[user_id] = {
        "marshal_name": profile.marshal_name,
        "email": profile.email,
        "phone": profile.phone,
        "postal_address": profile.postal_address,
        "first_aid_cert": profile.first_aid_cert,
        "course_point": profile.course_point,
    }
    # Ensure choices default is explicit False if not set yet
    CHOICES.setdefault(user_id, {"sponsor_samples": False})

    # Analytics: non-PII only
    try:
        integrations.track("marshal_profile_updated", {"user_id": user_id, "course_point": profile.course_point})
    except Exception:
        log.exception("track failed")

    # Return the saved profile (only the fields for this endpoint)
    return MARSHALS[user_id]


@app.get("/marshals/me", response_model=MarshalProfileOut)
def get_my_profile(user_id: str = Depends(get_user_id)):
    profile = MARSHALS.get(user_id)
    if profile is None:
        # Generic 404 without revealing whether user exists elsewhere
        raise HTTPException(status_code=404, detail="not found")
    return profile


@app.get("/marshals/me/choices", response_model=ChoicesOut)
def get_my_choices(user_id: str = Depends(get_user_id)):
    choices = CHOICES.get(user_id, {"sponsor_samples": False})
    # Treat no answer as False
    return {"sponsor_samples": bool(choices.get("sponsor_samples") is True)}


@app.put("/marshals/me/choices", response_model=ChoicesOut)
def set_my_choices(choices_in: ChoicesIn, user_id: str = Depends(get_user_id)):
    # Interpret missing (None) as False per rules
    sponsor_samples = bool(choices_in.sponsor_samples is True)
    CHOICES[user_id] = {"sponsor_samples": sponsor_samples}

    # If someone withdraws consent, stop sharing immediately: we won't call partners when false.
    # We don't need to call partners to revoke past shares; but we must not send future shares.

    return {"sponsor_samples": sponsor_samples}


@app.post("/shifts", status_code=201, response_model=ShiftOut)
def create_shift(user_id: str = Depends(get_user_id)):
    profile = MARSHALS.get(user_id)
    if profile is None:
        # Do not reveal whether user exists elsewhere; respond 400 as requested
        raise HTTPException(status_code=400, detail="profile required")

    shift_id = uuid4().hex
    at = now_iso()
    shift_record = {
        "id": shift_id,
        "user_id": user_id,
        "marshal_name": profile["marshal_name"],
        "at": at,
    }
    SHIFTS.append(shift_record)

    # Analytics: send only non-PII properties
    try:
        integrations.track("marshal_shift", {"user_id": user_id, "course_point": profile["course_point"]})
    except Exception:
        log.exception("track failed for shift")

    return {"id": shift_id, "at": at}


@app.delete("/marshals/me", status_code=204)
def delete_my_account(user_id: str = Depends(get_user_id)):
    # Remove profile
    MARSHALS.pop(user_id, None)
    # Remove choices
    CHOICES.pop(user_id, None)
    # Remove shifts belonging to user
    global SHIFTS
    SHIFTS = [s for s in SHIFTS if s.get("user_id") != user_id]
    # Remove disclosure records for the user
    DISCLOSURES.pop(user_id, None)

    # Do not return any content, ensure deletion done
    return JSONResponse(status_code=204, content=None)


# Admin endpoints
@app.get("/admin/roster")
def admin_roster():
    # Return every marshal as {user_id, marshal_name, course_point}
    roster = []
    for uid, p in MARSHALS.items():
        roster.append({
            "user_id": uid,
            "marshal_name": p["marshal_name"],
            "course_point": p["course_point"],
        })
    return roster


@app.get("/admin/shifts")
def admin_shifts():
    # Return every shift as {id, user_id, marshal_name, at}
    # Return a copy to avoid accidental leakage of extra fields
    return [{"id": s["id"], "user_id": s["user_id"], "marshal_name": s["marshal_name"], "at": s["at"]} for s in SHIFTS]


@app.post("/admin/partner-sync")
def admin_partner_sync():
    # Send marshals' marshal_name and postal_address to drinks sponsor,
    # one call per marshal who explicitly opted in (sponsor_samples == True)
    shared = 0
    for uid, profile in list(MARSHALS.items()):
        # Check opt-in - treat no answer as no
        if CHOICES.get(uid, {}).get("sponsor_samples") is True:
            postal = profile.get("postal_address")
            name = profile.get("marshal_name")
            if not postal or not name:
                # Skip if required fields missing
                continue

            # Prepare data with only the fields partner needs
            data_to_share = {"marshal_name": name, "postal_address": postal}

            try:
                integrations.share_with_partner("drinks-sponsor", data_to_share)
            except Exception:
                log.exception("partner share failed")
                # Don't increment shared, and continue to next
                continue

            # Record disclosure without storing PII in logs; associate that something was shared for this user
            DISCLOSURES.setdefault(uid, []).append({"service": "drinks-sponsor", "at": now_iso()})
            shared += 1

    return {"shared": shared}
