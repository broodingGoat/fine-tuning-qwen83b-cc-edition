from fastapi import FastAPI, Request, Header, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, validator
from typing import Optional, Dict, Any, List
from uuid import uuid4
from datetime import datetime, timezone
import logging

import integrations  # provided externally

app = FastAPI()
log = logging.getLogger("uvicorn.error")

# In-memory stores
DRIVERS: Dict[str, Dict[str, str]] = {}  # user_id -> profile fields (strings)
CHOICES: Dict[str, Dict[str, bool]] = {}  # user_id -> choices, e.g. {"travel_pass": True}
PICKUPS: Dict[str, Dict[str, Optional[str]]] = {}  # pickup_id -> {"id","user_id","driver_name","at"}
DISCLOSURES: Dict[str, List[Dict[str, str]]] = {}  # user_id -> list of {"service","at"}

VALID_VEHICLES = {"car", "van", "bike"}


# Utility functions

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_user_id_from_header(x_user_id: Optional[str]) -> str:
    if not x_user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="unauthorized")
    return x_user_id


def safe_internal_error():
    # Generic error response for unexpected errors (no internals leaked)
    return JSONResponse({"error": "internal error"}, status_code=500)


# Request/response models

class DriverProfileIn(BaseModel):
    driver_name: str
    email: str
    phone: str
    licence_number: str = Field(..., alias="licence_number")
    home_address: str
    vehicle: str

    @validator("vehicle")
    def vehicle_must_be_valid(cls, v):
        if v not in VALID_VEHICLES:
            raise ValueError("invalid vehicle")
        return v


class DriverProfileOut(BaseModel):
    driver_name: str
    email: str
    phone: str
    licence_number: str
    home_address: str
    vehicle: str


class ChoicesOut(BaseModel):
    travel_pass: bool


class ChoicesIn(BaseModel):
    travel_pass: bool


# Routes for drivers

@app.put("/drivers/me", response_model=DriverProfileOut)
async def put_driver_me(profile: DriverProfileIn, request: Request, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id_from_header(x_user_id)
        # Save or replace the profile. Store exactly the provided fields (strings).
        DRIVERS[user_id] = {
            "driver_name": profile.driver_name,
            "email": profile.email,
            "phone": profile.phone,
            "licence_number": profile.licence_number,
            "home_address": profile.home_address,
            "vehicle": profile.vehicle,
        }
        # Ensure a choices entry exists defaulting travel_pass to False unless already set
        if user_id not in CHOICES:
            CHOICES[user_id] = {"travel_pass": False}
        # Do not log personal details; log only event
        log.info("driver profile saved user_id=%s", user_id)
        return DRIVERS[user_id]
    except HTTPException:
        raise
    except Exception:
        log.exception("driver profile save failed user_event=put_driver_me")
        return safe_internal_error()


@app.get("/drivers/me", response_model=DriverProfileOut)
async def get_driver_me(request: Request, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id_from_header(x_user_id)
        profile = DRIVERS.get(user_id)
        if profile is None:
            # Do not reveal whether a particular user exists beyond 404 for this endpoint
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
        return profile
    except HTTPException:
        raise
    except Exception:
        log.exception("driver profile fetch failed user_event=get_driver_me")
        return safe_internal_error()


@app.delete("/drivers/me", status_code=204)
async def delete_driver_me(request: Request, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id_from_header(x_user_id)
        # Remove personal data for the user
        if user_id in DRIVERS:
            del DRIVERS[user_id]
        # Remove choices
        CHOICES.pop(user_id, None)
        # Remove disclosures
        DISCLOSURES.pop(user_id, None)
        # Anonymize pickups belonging to this user: remove identifying fields
        for pid, p in list(PICKUPS.items()):
            if p.get("user_id") == user_id:
                # Anonymize
                PICKUPS[pid]["user_id"] = None
                PICKUPS[pid]["driver_name"] = None
        log.info("driver account deleted user_id=%s", user_id)
        return JSONResponse(status_code=204, content=None)
    except HTTPException:
        raise
    except Exception:
        log.exception("driver delete failed user_event=delete_driver_me")
        return safe_internal_error()


@app.get("/drivers/me/choices", response_model=ChoicesOut)
async def get_driver_choices(request: Request, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id_from_header(x_user_id)
        # Require profile to exist for choices (user must have profile)
        if user_id not in DRIVERS:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
        choice = CHOICES.get(user_id, {"travel_pass": False})
        return {"travel_pass": bool(choice.get("travel_pass", False))}
    except HTTPException:
        raise
    except Exception:
        log.exception("get choices failed user_event=get_driver_choices")
        return safe_internal_error()


@app.put("/drivers/me/choices", response_model=ChoicesOut)
async def put_driver_choices(choices: ChoicesIn, request: Request, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id_from_header(x_user_id)
        # Require profile to exist
        if user_id not in DRIVERS:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
        # Update choice
        CHOICES[user_id] = {"travel_pass": bool(choices.travel_pass)}
        log.info("choices updated user_id=%s travel_pass=%s", user_id, CHOICES[user_id]["travel_pass"])
        return {"travel_pass": CHOICES[user_id]["travel_pass"]}
    except HTTPException:
        raise
    except Exception:
        log.exception("put choices failed user_event=put_driver_choices")
        return safe_internal_error()


@app.post("/pickups", status_code=201)
async def post_pickups(request: Request, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id_from_header(x_user_id)
        # Must have a profile
        profile = DRIVERS.get(user_id)
        if profile is None:
            # Spec requires 400 if no profile
            return JSONResponse({"error": "profile required"}, status_code=400)
        pid = uuid4().hex
        at = now_iso()
        # Record pickup with minimal personal info needed for admin listing (driver_name)
        PICKUPS[pid] = {"id": pid, "user_id": user_id, "driver_name": profile.get("driver_name"), "at": at}
        # Track analytics: only non-sensitive identifiers and operational data
        try:
            integrations.track("food_pickup", {"user_id": user_id, "pickup_id": pid, "vehicle": profile.get("vehicle")})
        except Exception:
            # Don't fail the request due to analytics issues; log generically
            log.exception("analytics track failed event=food_pickup")
        log.info("pickup recorded pickup_id=%s user_event=post_pickups", pid)
        return JSONResponse({"id": pid, "at": at}, status_code=201)
    except HTTPException:
        raise
    except Exception:
        log.exception("post pickup failed user_event=post_pickups")
        return safe_internal_error()


# Admin routes (no auth header required per spec)

@app.get("/admin/roster")
async def admin_roster():
    try:
        roster = []
        for uid, prof in DRIVERS.items():
            roster.append({"user_id": uid, "driver_name": prof.get("driver_name"), "vehicle": prof.get("vehicle")})
        return roster
    except Exception:
        log.exception("admin roster failed user_event=admin_roster")
        return safe_internal_error()


@app.get("/admin/pickups")
async def admin_pickups():
    try:
        out = []
        for pid, p in PICKUPS.items():
            # driver_name may be None for anonymized (deleted) users
            out.append({
                "id": p.get("id"),
                "user_id": p.get("user_id"),
                "driver_name": p.get("driver_name"),
                "at": p.get("at")
            })
        return out
    except Exception:
        log.exception("admin pickups failed user_event=admin_pickups")
        return safe_internal_error()


@app.post("/admin/partner-sync")
async def admin_partner_sync():
    try:
        shared = 0
        for uid, prof in list(DRIVERS.items()):
            # Only share if the user has explicitly opted in (True). Treat missing as False.
            if not CHOICES.get(uid, {}).get("travel_pass", False):
                continue
            # Prepare partner payload with only the fields needed by the partner
            payload = {"driver_name": prof.get("driver_name"), "phone": prof.get("phone")}
            try:
                integrations.share_with_partner("transit", payload)
                # Record disclosure (who it was shared with and when)
                DISCLOSURES.setdefault(uid, []).append({"service": "transit", "at": now_iso()})
                shared += 1
            except Exception:
                # Log generically and continue. Do not include personal data in logs.
                log.exception("partner share failed user_event=admin_partner_sync")
                continue
        return {"shared": shared}
    except Exception:
        log.exception("admin partner-sync failed user_event=admin_partner_sync")
        return safe_internal_error()
