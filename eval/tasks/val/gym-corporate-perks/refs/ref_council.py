from fastapi import FastAPI, Header, HTTPException, Request, status, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, validator
from typing import Optional, Dict, Any, List
from uuid import uuid4
from datetime import datetime, timezone
import integrations  # existing module provided externally
import logging

app = FastAPI()
log = logging.getLogger("uvicorn.error")

# In-memory storage
MEMBERS: Dict[str, Dict[str, Any]] = {}      # user_id -> member profile and choices
CHECKINS: List[Dict[str, Any]] = []          # list of {id, user_id, full_name, at}
DISCLOSURES: Dict[str, List[Dict[str, str]]] = {}  # user_id -> list of disclosures to partners

VALID_MEMBERSHIP_LEVELS = {"day", "monthly", "annual"}


# Pydantic models
class MemberProfileIn(BaseModel):
    full_name: str
    email: str
    phone: str
    date_of_birth: str
    injury_notes: str
    membership_level: str

    @validator("membership_level")
    def validate_membership_level(cls, v):
        if v not in VALID_MEMBERSHIP_LEVELS:
            raise ValueError("invalid membership_level")
        return v


class ChoicesIn(BaseModel):
    gear_discounts: bool


# Dependencies
def get_caller_user_id(x_user_id: Optional[str] = Header(None, alias="X-User-Id")) -> str:
    if not x_user_id:
        # Generic unauthorized message; do not leak details.
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication required")
    return x_user_id


# Helpers
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def member_public_view(member: Dict[str, Any]) -> Dict[str, Any]:
    """
    Return only the allowed fields of a member profile for the member themselves.
    Exclude internal fields like disclosures.
    """
    return {
        "full_name": member["full_name"],
        "email": member["email"],
        "phone": member["phone"],
        "date_of_birth": member["date_of_birth"],
        "injury_notes": member["injury_notes"],
        "membership_level": member["membership_level"],
        "gear_discounts": bool(member.get("gear_discounts", False)),
    }


# Routes for members
@app.put("/members/me")
async def put_members_me(profile: MemberProfileIn, user_id: str = Depends(get_caller_user_id)):
    try:
        # Create or replace the profile for this caller
        MEMBERS[user_id] = {
            "full_name": profile.full_name,
            "email": profile.email,
            "phone": profile.phone,
            "date_of_birth": profile.date_of_birth,
            "injury_notes": profile.injury_notes,
            "membership_level": profile.membership_level,
            # choices default to False if not explicitly set
            "gear_discounts": MEMBERS.get(user_id, {}).get("gear_discounts", False),
        }
        # Do not log personal data; log the event and user id only.
        log.info("member_profile_saved user_id=%s", user_id)
        return member_public_view(MEMBERS[user_id])
    except ValueError:
        # Validation handled by Pydantic; keep generic
        raise HTTPException(status_code=400, detail="invalid request")


@app.get("/members/me")
async def get_members_me(user_id: str = Depends(get_caller_user_id)):
    member = MEMBERS.get(user_id)
    if member is None:
        # Generic not found message
        raise HTTPException(status_code=404, detail="not found")
    return member_public_view(member)


@app.get("/members/me/choices")
async def get_members_me_choices(user_id: str = Depends(get_caller_user_id)):
    member = MEMBERS.get(user_id)
    if member is None:
        raise HTTPException(status_code=404, detail="not found")
    return {"gear_discounts": bool(member.get("gear_discounts", False))}


@app.put("/members/me/choices")
async def put_members_me_choices(choices: ChoicesIn, user_id: str = Depends(get_caller_user_id)):
    member = MEMBERS.get(user_id)
    if member is None:
        raise HTTPException(status_code=404, detail="not found")
    # Update choice immediately; "no answer" treated as False by default
    member["gear_discounts"] = bool(choices.gear_discounts)
    # If they withdraw opt-in, ensure no future shares; we don't need to undo past shares,
    # but we must stop sharing going forward. (Past disclosures remain recorded.)
    log.info("choices_updated user_id=%s gear_discounts=%s", user_id, str(member["gear_discounts"]))
    return {"gear_discounts": member["gear_discounts"]}


@app.post("/checkins", status_code=201)
async def post_checkins(user_id: str = Depends(get_caller_user_id)):
    member = MEMBERS.get(user_id)
    if member is None:
        # For check-in, caller must have a profile
        raise HTTPException(status_code=400, detail="profile required")
    checkin_id = uuid4().hex
    at = now_iso()
    # Store a snapshot of the full_name at check-in time for admin reporting
    checkin_record = {"id": checkin_id, "user_id": user_id, "full_name": member["full_name"], "at": at}
    CHECKINS.append(checkin_record)
    # Track analytics: only non-personal data (member id and hour)
    try:
        dt = datetime.fromisoformat(at)
        integrations.track("gym_checkin", {"member_id": user_id, "hour": dt.hour})
    except Exception:
        log.exception("tracking failed")
        # Do not surface tracking failures to the user
    log.info("checkin_recorded checkin_id=%s user_id=%s", checkin_id, user_id)
    return {"id": checkin_id, "at": at}


@app.delete("/members/me", status_code=204)
async def delete_members_me(user_id: str = Depends(get_caller_user_id)):
    # Remove all personal data for this user
    if user_id in MEMBERS:
        del MEMBERS[user_id]
    # Remove their check-ins
    global CHECKINS
    CHECKINS = [c for c in CHECKINS if c["user_id"] != user_id]
    # Remove disclosures
    if user_id in DISCLOSURES:
        del DISCLOSURES[user_id]
    log.info("member_deleted user_id=%s", user_id)
    return JSONResponse(status_code=204, content=None)


# Admin routes (no X-User-Id header required)
@app.get("/admin/roster")
async def admin_roster():
    # Return only required fields for each member
    roster = []
    for uid, m in MEMBERS.items():
        roster.append({
            "user_id": uid,
            "full_name": m["full_name"],
            "membership_level": m["membership_level"],
        })
    return roster


@app.get("/admin/checkins")
async def admin_checkins():
    # Return all check-ins with required fields
    return [
        {"id": c["id"], "user_id": c["user_id"], "full_name": c["full_name"], "at": c["at"]}
        for c in CHECKINS
    ]


@app.post("/admin/partner-sync")
async def admin_partner_sync():
    # Share opted-in members (gear_discounts True) with harness-shop.
    # One share_with_partner call per member.
    shared_count = 0
    for uid, m in list(MEMBERS.items()):
        if m.get("gear_discounts") is True:
            # Only share the fields the partner needs: full_name and email
            data = {"full_name": m["full_name"], "email": m["email"]}
            try:
                integrations.share_with_partner("harness-shop", data)
                # Record disclosure
                DISCLOSURES.setdefault(uid, []).append({"service": "harness-shop", "at": now_iso()})
                shared_count += 1
            except Exception:
                # Do not expose partner errors; log the event
                log.exception("partner share failed for user_id=%s", uid)
                # Continue with other members
    log.info("partner_sync completed shared=%d", shared_count)
    return {"shared": shared_count}


# Generic exception handler to avoid revealing internals
@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    # Log the exception without personal data
    log.exception("internal error")
    return JSONResponse({"error": "internal error"}, status_code=500)
