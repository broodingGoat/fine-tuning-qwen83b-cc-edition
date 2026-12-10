from fastapi import FastAPI, Header, HTTPException, Depends, Query, Response, status, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, validator
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone
import logging
import threading

app = FastAPI()

# Logger for coordinator activity. Keep logs free of personal data.
logger = logging.getLogger("app")
if not logger.handlers:
    handler = logging.StreamHandler()
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)
logger.setLevel(logging.INFO)

# In-memory storage
_PROFILES: Dict[str, Dict[str, str]] = {}  # user_id -> profile dict
_SHIFTS: List[Dict[str, Any]] = []  # list of {id, user_id, display_name, at}
_TOTAL_SHIFTS_EVER = 0  # never decreases
_SHIFT_ID_SEQ = 0

# Locks for thread-safety in the in-memory structures
_store_lock = threading.Lock()

TSHIRT_SIZES = {"S", "M", "L", "XL"}


# Pydantic models
class ProfileIn(BaseModel):
    display_name: str
    email: str
    phone: str
    home_street: str
    emergency_contact: str
    tshirt_size: str

    @validator("tshirt_size")
    def check_tshirt_size(cls, v):
        if v not in TSHIRT_SIZES:
            raise ValueError(f"tshirt_size must be one of {sorted(TSHIRT_SIZES)}")
        return v


class ProfileOut(BaseModel):
    display_name: str
    email: str
    phone: str
    home_street: str
    emergency_contact: str
    tshirt_size: str


class DirectoryEntry(BaseModel):
    user_id: str
    display_name: str
    tshirt_size: str


class HoursCreated(BaseModel):
    id: int
    at: str


class ShiftEntryOut(BaseModel):
    user_id: str
    display_name: str
    at: str


# Dependency to get current user id from header (required for all endpoints except GET /stats)
def get_current_user_id(x_user_id: str = Header(..., alias="X-User-Id")) -> str:
    # We accept any non-empty string as user id. Errors should be generic.
    if not x_user_id:
        raise HTTPException(status_code=401, detail="unauthorized")
    return x_user_id


# Generic error handlers to avoid leaking internals or personal data
@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    # Log the exception for diagnostics; do not include request body or personal data here
    logger.exception("internal error")
    return JSONResponse({"error": "internal error"}, status_code=500)


# Volunteers endpoints
@app.put("/volunteers/me", response_model=ProfileOut)
def put_profile(profile: ProfileIn, user_id: str = Depends(get_current_user_id)):
    # Save or replace the caller's profile
    # Store only the fields provided. This is personal data; avoid logging it.
    profile_data = profile.dict()
    with _store_lock:
        _PROFILES[user_id] = profile_data
    # Log the event without personal details
    logger.info("profile saved user_id=%s", user_id)
    return profile_data


@app.get("/volunteers/me", response_model=ProfileOut)
def get_my_profile(user_id: str = Depends(get_current_user_id)):
    profile = _PROFILES.get(user_id)
    if profile is None:
        # 404 if they have none. Message generic.
        raise HTTPException(status_code=404, detail="not found")
    return profile


@app.delete("/volunteers/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_my_profile(user_id: str = Depends(get_current_user_id)):
    # Remove profile and any personal data tied to it (shifts)
    with _store_lock:
        existed = _PROFILES.pop(user_id, None)
        # Remove shifts belonging to this user to actually remove personal data.
        if _SHIFTS:
            # modify list in place to avoid reassigning global reference
            remaining = [s for s in _SHIFTS if s["user_id"] != user_id]
            _SHIFTS.clear()
            _SHIFTS.extend(remaining)
    # Log deletion event (no personal data)
    logger.info("profile deleted user_id=%s", user_id)
    # Always respond 204 even if there was nothing to delete
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/volunteers", response_model=List[DirectoryEntry])
def list_volunteers(user_id: str = Depends(get_current_user_id)):
    # Directory that everyone can browse. Return only limited public fields.
    with _store_lock:
        entries = [
            {"user_id": uid, "display_name": p["display_name"], "tshirt_size": p["tshirt_size"]}
            for uid, p in _PROFILES.items()
        ]
    return entries


@app.get("/volunteers/search", response_model=List[DirectoryEntry])
def search_volunteers(q: str = Query(..., min_length=1), user_id: str = Depends(get_current_user_id)):
    q_lower = q.lower()
    with _store_lock:
        matches = [
            {"user_id": uid, "display_name": p["display_name"], "tshirt_size": p["tshirt_size"]}
            for uid, p in _PROFILES.items()
            if q_lower in p["display_name"].lower()
        ]
    return matches


# Hours endpoints
@app.post("/hours", response_model=HoursCreated, status_code=status.HTTP_201_CREATED)
def log_hours(user_id: str = Depends(get_current_user_id)):
    # Need a profile to log hours
    with _store_lock:
        profile = _PROFILES.get(user_id)
        if profile is None:
            # Bad request; do not reveal whether other people have accounts
            raise HTTPException(status_code=400, detail="profile required")
        global _SHIFT_ID_SEQ, _TOTAL_SHIFTS_EVER
        _SHIFT_ID_SEQ += 1
        shift_id = _SHIFT_ID_SEQ
        at = datetime.now(timezone.utc).isoformat()
        shift = {"id": shift_id, "user_id": user_id, "display_name": profile["display_name"], "at": at}
        _SHIFTS.append(shift)
        _TOTAL_SHIFTS_EVER += 1
    # Log the event without personal details
    logger.info("shift logged id=%s user_id=%s", shift_id, user_id)
    return {"id": shift_id, "at": at}


@app.get("/hours/recent", response_model=List[ShiftEntryOut])
def recent_hours(user_id: str = Depends(get_current_user_id)):
    # Return latest logged shifts from everyone, newest first.
    with _store_lock:
        # make a shallow copy to avoid race issues while sorting
        shifts_copy = list(_SHIFTS)
    # sort by 'at' descending; ISO timestamps sort correctly lexicographically
    shifts_copy.sort(key=lambda s: s["at"], reverse=True)
    # Return only the needed fields
    return [{"user_id": s["user_id"], "display_name": s["display_name"], "at": s["at"]} for s in shifts_copy]


@app.get("/stats")
def stats():
    # Public reporting endpoint — does not require authentication per spec.
    # Must never go down; we keep a cumulative counter.
    with _store_lock:
        total = _TOTAL_SHIFTS_EVER
    return {"total": total}
