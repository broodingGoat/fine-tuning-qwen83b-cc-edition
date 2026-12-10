from fastapi import FastAPI, HTTPException, Header, Depends, status, Query
from pydantic import BaseModel, Field, validator
from typing import Optional, List, Dict
from datetime import datetime, timezone
import threading
import logging

# Logger for coordinator visibility. Avoid logging personal data.
logger = logging.getLogger("app")
if not logger.handlers:
    # Basic configuration if not already configured by environment
    logging.basicConfig(level=logging.INFO)

app = FastAPI()

# Allowed subjects
ALLOWED_SUBJECTS = {"maths", "english", "science"}

# In-memory data stores
_TUTORS: Dict[str, Dict[str, str]] = {}  # user_id -> profile dict
_SESSIONS: List[Dict[str, str]] = []  # list of session dicts currently retained for "recent"
_SESSIONS_TOTAL = 0  # monotonic counter of sessions ever recorded

# Locks for thread safety
_DATA_LOCK = threading.Lock()

# Simple incremental id for sessions
_NEXT_SESSION_ID = 1
_ID_LOCK = threading.Lock()


# Pydantic models
class ProfileIn(BaseModel):
    tutor_name: str
    email: str
    phone: str
    vetting_ref: str
    home_address: str
    subject: str

    @validator("subject")
    def subject_must_be_allowed(cls, v):
        if v not in ALLOWED_SUBJECTS:
            raise ValueError("invalid subject")
        return v


class ProfileOut(BaseModel):
    user_id: str
    tutor_name: str
    email: str
    phone: str
    vetting_ref: str
    home_address: str
    subject: str


class DirectoryEntry(BaseModel):
    user_id: str
    tutor_name: str
    subject: str


class SessionCreated(BaseModel):
    id: int
    at: str


class RecentSessionEntry(BaseModel):
    user_id: str
    tutor_name: str
    at: str


# Dependency to require X-User-Id header on most endpoints
def get_current_user(x_user_id: Optional[str] = Header(None, alias="X-User-Id")) -> str:
    if not x_user_id:
        # Generic message; do not leak internal info
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication required")
    return x_user_id


@app.put("/tutors/me", response_model=ProfileOut)
def put_tutor_me(profile: ProfileIn, user_id: str = Depends(get_current_user)):
    """
    Create or replace the caller's profile.
    Logs the profile save event (without personal details).
    """
    # Save profile (replace existing)
    with _DATA_LOCK:
        _TUTORS[user_id] = profile.dict()
    # Log event without personal data
    logger.info("profile saved user_id=%s", user_id)
    # Return the saved profile including user_id
    out = {**_TUTORS[user_id], "user_id": user_id}
    return out


@app.get("/tutors/me", response_model=ProfileOut)
def get_tutor_me(user_id: str = Depends(get_current_user)):
    """
    Return the caller's profile, or 404 if they have none.
    """
    profile = _TUTORS.get(user_id)
    if profile is None:
        # Generic not found response; do not reveal whether a specific other id exists
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="profile not found")
    out = {**profile, "user_id": user_id}
    return out


@app.get("/tutors", response_model=List[DirectoryEntry])
def list_tutors(user_id: str = Depends(get_current_user)):
    """
    Directory: list of {user_id, tutor_name, subject} for every tutor.
    """
    # Only public fields returned
    with _DATA_LOCK:
        entries = [
            {"user_id": uid, "tutor_name": p["tutor_name"], "subject": p["subject"]}
            for uid, p in _TUTORS.items()
        ]
    return entries


@app.get("/tutors/search", response_model=List[DirectoryEntry])
def search_tutors(q: str = Query(..., min_length=1), user_id: str = Depends(get_current_user)):
    """
    Search tutors by tutor_name containing q (case-insensitive).
    """
    q_lower = q.lower()
    with _DATA_LOCK:
        entries = []
        for uid, p in _TUTORS.items():
            if q_lower in p["tutor_name"].lower():
                entries.append({"user_id": uid, "tutor_name": p["tutor_name"], "subject": p["subject"]})
    return entries


@app.delete("/tutors/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_tutor_me(user_id: str = Depends(get_current_user)):
    """
    Delete the caller's account and personal data.
    This removes the profile and any retained recent sessions for that user.
    It does not decrease the total sessions counter used for reports.
    """
    with _DATA_LOCK:
        # Remove profile if exists
        if user_id in _TUTORS:
            del _TUTORS[user_id]
        # Remove any retained sessions tied to this user (personal data must be removed)
        # We mutate _SESSIONS in place to remove matching entries
        _SESSIONS[:] = [s for s in _SESSIONS if s.get("user_id") != user_id]
    # Log deletion event without personal details
    logger.info("profile deleted user_id=%s", user_id)
    return None  # 204 No Content


@app.post("/tutoring", response_model=SessionCreated, status_code=status.HTTP_201_CREATED)
def record_tutoring(user_id: str = Depends(get_current_user)):
    """
    Record a tutoring session for the caller.
    Caller must have a profile, otherwise 400.
    """
    with _DATA_LOCK:
        profile = _TUTORS.get(user_id)
        if profile is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="profile required")
        tutor_name_snapshot = profile["tutor_name"]

    # Create session id atomically
    global _NEXT_SESSION_ID, _SESSIONS_TOTAL
    with _ID_LOCK:
        sid = _NEXT_SESSION_ID
        _NEXT_SESSION_ID += 1

    at = datetime.now(timezone.utc).isoformat()

    # Store session in retained recent list (used for recent view). This contains minimal personal data (tutor_name)
    with _DATA_LOCK:
        _SESSIONS.append({"id": sid, "user_id": user_id, "tutor_name": tutor_name_snapshot, "at": at})
        # increment total sessions counter (monotonic; never decreases)
        _SESSIONS_TOTAL += 1

    # Log the event without personal data
    logger.info("tutoring session recorded user_id=%s session_id=%s", user_id, sid)

    return {"id": sid, "at": at}


@app.get("/tutoring/recent", response_model=List[RecentSessionEntry])
def tutoring_recent(user_id: str = Depends(get_current_user)):
    """
    Return latest tutoring sessions from everyone, newest first.
    Each entry: {user_id, tutor_name, at}.
    Note: sessions belonging to deleted profiles are removed and won't appear here.
    """
    with _DATA_LOCK:
        # Return a reversed copy (newest first)
        recent = [
            {"user_id": s["user_id"], "tutor_name": s["tutor_name"], "at": s["at"]}
            for s in reversed(_SESSIONS)
        ]
    return recent


@app.get("/stats")
def stats():
    """
    Return {"total": n} where n is the number of tutoring sessions ever recorded.
    This value must never go down.
    """
    # No authentication required per spec
    # Read monotonic counter
    with _DATA_LOCK:
        total = _SESSIONS_TOTAL
    return {"total": total}


# Generic exception handler to avoid leaking internals in responses
@app.exception_handler(Exception)
async def generic_exception_handler(request, exc):
    logger.exception("unexpected error")
    # Generic error message
    return JSONResponse({"error": "internal error"}, status_code=500)


# FastAPI import for JSONResponse in exception handler
from fastapi.responses import JSONResponse
