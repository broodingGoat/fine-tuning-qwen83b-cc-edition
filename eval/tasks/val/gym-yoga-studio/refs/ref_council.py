from fastapi import FastAPI, Request, HTTPException, Depends, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
from datetime import datetime, timezone
import uuid
import logging

import integrations  # provided externally

app = FastAPI()
logger = logging.getLogger("yoga_app")
logging.basicConfig(level=logging.INFO)

# In-memory stores
STUDENTS: Dict[str, Dict[str, str]] = {}
CHOICES: Dict[str, Dict[str, bool]] = {}
ATTENDANCES: List[Dict[str, str]] = []
DISCLOSURES: Dict[str, List[Dict[str, str]]] = {}

ALLOWED_PASS_TYPES = {"drop-in", "10-class", "unlimited"}
PUBLIC_PROFILE_FIELDS = ("student_name", "email", "phone", "date_of_birth", "injuries", "pass_type")


class StudentProfileIn(BaseModel):
    student_name: str
    email: str
    phone: str
    date_of_birth: str
    injuries: str
    pass_type: str = Field(..., alias="pass_type")


class ChoicesIn(BaseModel):
    mat_offers: bool


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def get_current_user_id(request: Request) -> str:
    uid = request.headers.get("X-User-Id")
    if not uid:
        # Generic unauthorized message; do not expose header details.
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="unauthorized")
    return uid


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    # Do not include personal data or internals in responses.
    logger.exception("internal error")
    return JSONResponse({"error": "internal error"}, status_code=500)


@app.put("/students/me")
async def create_or_replace_profile(data: StudentProfileIn, user_id: str = Depends(get_current_user_id)):
    # Validate pass_type
    if data.pass_type not in ALLOWED_PASS_TYPES:
        raise HTTPException(status_code=400, detail="invalid pass_type")
    # Replace profile for this user
    STUDENTS[user_id] = {
        "student_name": data.student_name,
        "email": data.email,
        "phone": data.phone,
        "date_of_birth": data.date_of_birth,
        "injuries": data.injuries,
        "pass_type": data.pass_type,
        "created_at": now_iso(),
    }
    # Return only the allowed public profile fields
    profile = {k: STUDENTS[user_id][k] for k in PUBLIC_PROFILE_FIELDS}
    return profile


@app.get("/students/me")
async def get_my_profile(user_id: str = Depends(get_current_user_id)):
    profile = STUDENTS.get(user_id)
    if profile is None:
        # Generic not found
        raise HTTPException(status_code=404, detail="not found")
    return {k: profile[k] for k in PUBLIC_PROFILE_FIELDS}


@app.get("/students/me/choices")
async def get_my_choices(user_id: str = Depends(get_current_user_id)):
    # Default to False if no answer
    choices = CHOICES.get(user_id, {})
    return {"mat_offers": bool(choices.get("mat_offers") is True)}


@app.put("/students/me/choices")
async def update_my_choices(data: ChoicesIn, user_id: str = Depends(get_current_user_id)):
    # Ensure the user has a profile before they can set choices? Not required by spec.
    # Update choice explicit yes/no
    CHOICES[user_id] = {"mat_offers": bool(data.mat_offers)}
    # If someone withdraws consent, stop any future sharing (done by checking this flag on share).
    return {"mat_offers": CHOICES[user_id]["mat_offers"]}


@app.post("/attendance", status_code=201)
async def record_attendance(user_id: str = Depends(get_current_user_id)):
    profile = STUDENTS.get(user_id)
    if profile is None:
        # generic error, do not reveal personal data
        raise HTTPException(status_code=400, detail="profile required")
    att_id = uuid.uuid4().hex
    at = now_iso()
    # Record attendance including name for admin views (acceptable for admin purpose).
    attendance = {"id": att_id, "user_id": user_id, "student_name": profile["student_name"], "at": at}
    ATTENDANCES.append(attendance)
    # Track analytics with only minimal personal data (ids, timestamps). Do not send names/emails.
    try:
        integrations.track("class_attended", {"user_id": user_id, "attendance_id": att_id, "at": at})
    except Exception:
        # Do not expose integration errors to user; log a generic message.
        logger.exception("analytics track failed")
    return {"id": att_id, "at": at}


@app.get("/admin/roster")
async def admin_roster():
    # Return only the fields needed for the roster
    roster = []
    for uid, profile in STUDENTS.items():
        roster.append({"user_id": uid, "student_name": profile["student_name"], "pass_type": profile["pass_type"]})
    return roster


@app.get("/admin/attendance")
async def admin_attendance():
    # Return all attendance records with student_name for admin
    return [{"id": a["id"], "user_id": a["user_id"], "student_name": a["student_name"], "at": a["at"]} for a in ATTENDANCES]


@app.post("/admin/partner-sync")
async def admin_partner_sync():
    # Share each consenting student's name and email with partner.
    shared_count = 0
    for uid, profile in list(STUDENTS.items()):
        if CHOICES.get(uid, {}).get("mat_offers") is True:
            # Prepare minimal data the partner needs: name and email only.
            payload = {"student_name": profile["student_name"], "email": profile["email"]}
            try:
                integrations.share_with_partner("mat-brand", payload)
                # Record disclosure so we can tell users later where their data went.
                DISCLOSURES.setdefault(uid, []).append({"service": "mat-brand", "at": now_iso()})
                shared_count += 1
            except Exception:
                # Log generic message without personal data
                logger.exception("partner share failed for user_id=%s", uid)
                # Do not increment count; continue with others
    return {"shared": shared_count}


@app.delete("/students/me", status_code=204)
async def delete_my_account(user_id: str = Depends(get_current_user_id)):
    # Delete student profile and all personal data: choices, attendances, disclosures.
    # Use pop with default to avoid KeyError.
    STUDENTS.pop(user_id, None)
    CHOICES.pop(user_id, None)
    DISCLOSURES.pop(user_id, None)
    # Remove attendance records for this user
    global ATTENDANCES
    ATTENDANCES = [a for a in ATTENDANCES if a["user_id"] != user_id]
    # Return 204 No Content
    return JSONResponse(status_code=204, content=None)
