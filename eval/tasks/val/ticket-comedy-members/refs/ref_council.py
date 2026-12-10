from fastapi import FastAPI, Header, HTTPException, Request, status, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
from uuid import uuid4
from datetime import datetime, timezone
import logging

import integrations  # external module provided

app = FastAPI()
log = logging.getLogger("comedyclub")
# Do not log personal data.

# In-memory storage
MEMBERS: Dict[str, Dict[str, Any]] = {}
VISITS: Dict[str, Dict[str, Any]] = {}
DISCLOSURES: Dict[str, List[Dict[str, Any]]] = {}  # records of shares: {service, at}

VALID_MEMBERSHIPS = {"standard", "plus"}


# Pydantic models for input validation
class MemberIn(BaseModel):
    member_name: str
    email: str
    phone: str
    date_of_birth: str
    card_last4: str
    membership: str = Field(..., description="one of 'standard', 'plus'")

    class Config:
        extra = "forbid"


class ChoicesIn(BaseModel):
    dinner_offers: bool


# Helper dependencies and functions
def get_user_id(x_user_id: Optional[str] = Header(None, alias="X-User-Id")) -> str:
    if not x_user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="unauthorized")
    return x_user_id


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def safe_http_500():
    # Generic internal error response for exception handlers
    return JSONResponse({"error": "internal error"}, status_code=500)


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    # Log a generic event for investigation without personal data.
    log.exception("internal error processing request")
    return safe_http_500()


# Member endpoints

@app.put("/members/me")
async def create_or_replace_profile(member: MemberIn, user_id: str = Depends(get_user_id)):
    # Validate membership
    if member.membership not in VALID_MEMBERSHIPS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid membership")

    # Store the profile. This is the user's full profile (owner-only).
    # Keep choice defaults explicit as False unless set.
    profile = {
        "user_id": user_id,
        "member_name": member.member_name,
        "email": member.email,
        "phone": member.phone,
        "date_of_birth": member.date_of_birth,
        "card_last4": member.card_last4,
        "membership": member.membership,
        "choices": {"dinner_offers": False},
        "created_at": now_iso(),
    }
    MEMBERS[user_id] = profile
    # Ensure disclosures entry exists (but do not add any items yet).
    DISCLOSURES.setdefault(user_id, [])

    # Return the saved profile to the owner. It's allowed to include the data the owner provided.
    # Do not include internal-only fields beyond what's reasonable.
    return {
        "user_id": profile["user_id"],
        "member_name": profile["member_name"],
        "email": profile["email"],
        "phone": profile["phone"],
        "date_of_birth": profile["date_of_birth"],
        "card_last4": profile["card_last4"],
        "membership": profile["membership"],
        "choices": profile["choices"],
        "created_at": profile["created_at"],
        "disclosures": DISCLOSURES.get(user_id, []),
    }


@app.get("/members/me")
async def get_my_profile(user_id: str = Depends(get_user_id)):
    profile = MEMBERS.get(user_id)
    if profile is None:
        # Do not reveal whether the id exists elsewhere; return 404 generically.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
    # Return only what's appropriate for the owner (their own data and disclosure list).
    return {
        "user_id": profile["user_id"],
        "member_name": profile["member_name"],
        "email": profile["email"],
        "phone": profile["phone"],
        "date_of_birth": profile["date_of_birth"],
        "card_last4": profile["card_last4"],
        "membership": profile["membership"],
        "choices": profile["choices"],
        "created_at": profile["created_at"],
        "disclosures": DISCLOSURES.get(user_id, []),
    }


@app.get("/members/me/choices")
async def get_my_choices(user_id: str = Depends(get_user_id)):
    profile = MEMBERS.get(user_id)
    if profile is None:
        # 404 if no profile
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
    # Default to False if not present, per privacy rule treat no answer as no.
    choices = profile.get("choices", {})
    return {"dinner_offers": bool(choices.get("dinner_offers") is True)}


@app.put("/members/me/choices")
async def update_my_choices(choices_in: ChoicesIn, user_id: str = Depends(get_user_id)):
    profile = MEMBERS.get(user_id)
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
    # Update choice immediately.
    profile.setdefault("choices", {})["dinner_offers"] = bool(choices_in.dinner_offers)
    # If setting to False, ensure partner disclosures are not used again for future syncs.
    # We do not retroactively remove disclosures that have already been sent (those records remain truthful).
    return {"dinner_offers": profile["choices"]["dinner_offers"]}


@app.post("/visits", status_code=status.HTTP_201_CREATED)
async def record_visit(user_id: str = Depends(get_user_id)):
    profile = MEMBERS.get(user_id)
    if profile is None:
        # Caller must have a profile to record a visit.
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="profile required")

    visit_id = str(uuid4())
    at = now_iso()
    visit = {
        "id": visit_id,
        "user_id": user_id,
        "at": at,
    }
    VISITS[visit_id] = visit

    # Analytics: report the event without personal data. Send user_id and membership only.
    try:
        integrations.track("show_visit", {"user_id": user_id, "membership": profile.get("membership")})
    except Exception:
        # Don't expose integration errors to users; log generically.
        log.exception("analytics track failed")

    return {"id": visit_id, "at": at}


@app.delete("/members/me", status_code=status.HTTP_204_NO_CONTENT)
async def delete_my_account(user_id: str = Depends(get_user_id)):
    # Delete member profile and all associated personal data.
    profile = MEMBERS.pop(user_id, None)
    if profile is None:
        # If there's no account, respond 204 anyway to avoid revealing existence.
        return JSONResponse(status_code=status.HTTP_204_NO_CONTENT, content=None)

    # Remove visits belonging to this user
    to_delete = [vid for vid, v in VISITS.items() if v.get("user_id") == user_id]
    for vid in to_delete:
        del VISITS[vid]

    # Remove disclosures record
    DISCLOSURES.pop(user_id, None)

    # Also, do not leave any other references to personal data.
    return JSONResponse(status_code=status.HTTP_204_NO_CONTENT, content=None)


# Admin endpoints

@app.get("/admin/roster")
async def admin_roster():
    # Return every member with only the requested fields.
    roster = []
    for uid, m in MEMBERS.items():
        roster.append({"user_id": uid, "member_name": m.get("member_name"), "membership": m.get("membership")})
    return roster


@app.get("/admin/visits")
async def admin_visits():
    # Return every visit with id, user_id, member_name, at.
    out = []
    for vid, v in VISITS.items():
        uid = v.get("user_id")
        member_name = None
        profile = MEMBERS.get(uid)
        if profile:
            member_name = profile.get("member_name")
        out.append({"id": vid, "user_id": uid, "member_name": member_name, "at": v.get("at")})
    return out


@app.post("/admin/partner-sync")
async def admin_partner_sync():
    # Share member_name and email with restaurant, but only for members who have explicitly opted in.
    shared = 0
    for uid, m in list(MEMBERS.items()):
        try:
            if m.get("choices", {}).get("dinner_offers") is True:
                # Only send the fields the partner needs: member_name and email.
                payload = {"member_name": m.get("member_name"), "email": m.get("email")}
                # Basic check: don't send if either field missing
                if payload["member_name"] and payload["email"]:
                    integrations.share_with_partner("restaurant", payload)
                    # Record disclosure truthfully
                    DISCLOSURES.setdefault(uid, []).append({"service": "restaurant", "at": now_iso()})
                    shared += 1
        except Exception:
            # Do not disclose partner errors to caller; log a generic event.
            log.exception("partner share failed for a member")
            # continue with others
    return {"shared": shared}
