from fastapi import FastAPI, Header, HTTPException, status, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, validator
from typing import Optional, Dict, Any, List
from datetime import datetime
import uuid
import logging

import integrations  # provided externally: track(event, properties) and share_with_partner(partner, data)

app = FastAPI()
log = logging.getLogger("uvicorn.error")

# In-memory stores
MEMBERS: Dict[str, Dict[str, Any]] = {}
# Each member: {
#   "member_name": str,
#   "email": str,
#   "phone": str,
#   "delivery_address": str,
#   "dietary_needs": str,
#   "points_tier": str,
#   "choices": {"recipe_offers": bool}
# }

PURCHASES: List[Dict[str, Any]] = []
# Each purchase: { "id": str, "user_id": str, "member_name": str, "at": iso_datetime }

DISCLOSURES: Dict[str, List[Dict[str, Any]]] = {}
# Each entry: {"service": str, "at": iso_datetime, "fields": List[str]}


ALLOWED_TIERS = {"green", "silver", "gold"}


# Request models
class ProfileIn(BaseModel):
    member_name: str
    email: str
    phone: str
    delivery_address: str
    dietary_needs: str
    points_tier: str

    @validator("points_tier")
    def validate_tier(cls, v):
        if v not in ALLOWED_TIERS:
            raise ValueError("invalid points_tier")
        return v


class ChoicesIn(BaseModel):
    recipe_offers: bool


# Helpers
def now_iso() -> str:
    return datetime.utcnow().isoformat() + "Z"


def get_user_id(x_user_id: Optional[str]) -> str:
    if not x_user_id:
        # Do not reveal details; generic unauthorized
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="unauthorized")
    return x_user_id


def member_public_fields(member: Dict[str, Any]) -> Dict[str, str]:
    # For returning the saved profile to the member: only the fields they manage
    keys = ["member_name", "email", "phone", "delivery_address", "dietary_needs", "points_tier"]
    return {k: member[k] for k in keys}


# Routes for club members
@app.put("/club/me")
async def put_profile(profile: ProfileIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id(x_user_id)
        # Replace or create profile. Keep choices if already present; otherwise default.
        prev_choices = MEMBERS.get(user_id, {}).get("choices", {"recipe_offers": False})
        MEMBERS[user_id] = {
            "member_name": profile.member_name,
            "email": profile.email,
            "phone": profile.phone,
            "delivery_address": profile.delivery_address,
            "dietary_needs": profile.dietary_needs,
            "points_tier": profile.points_tier,
            "choices": prev_choices,
        }
        # Return the saved profile (only the fields listed)
        return member_public_fields(MEMBERS[user_id])
    except HTTPException:
        raise
    except Exception:
        log.exception("profile save failed user_id=%s", x_user_id or "<missing>")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.get("/club/me")
async def get_profile(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id(x_user_id)
        profile = MEMBERS.get(user_id)
        if profile is None:
            # Do not reveal whether other user exists; user asked for their own profile.
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
        return member_public_fields(profile)
    except HTTPException:
        raise
    except Exception:
        log.exception("profile fetch failed user_id=%s", x_user_id or "<missing>")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.get("/club/me/choices")
async def get_choices(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id(x_user_id)
        profile = MEMBERS.get(user_id)
        if profile is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
        return {"recipe_offers": bool(profile.get("choices", {}).get("recipe_offers") is True)}
    except HTTPException:
        raise
    except Exception:
        log.exception("choices fetch failed user_id=%s", x_user_id or "<missing>")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.put("/club/me/choices")
async def put_choices(choices: ChoicesIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id(x_user_id)
        profile = MEMBERS.get(user_id)
        if profile is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
        # Update choice immediately
        profile.setdefault("choices", {})["recipe_offers"] = bool(choices.recipe_offers)
        return {"recipe_offers": profile["choices"]["recipe_offers"]}
    except HTTPException:
        raise
    except Exception:
        log.exception("choices update failed user_id=%s", x_user_id or "<missing>")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.post("/purchases", status_code=status.HTTP_201_CREATED)
async def create_purchase(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id(x_user_id)
        profile = MEMBERS.get(user_id)
        if profile is None:
            # As spec: respond 400 if they need a profile
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="missing profile")
        purchase_id = uuid.uuid4().hex
        at = now_iso()
        purchase = {
            "id": purchase_id,
            "user_id": user_id,
            # store member_name so admin can see who made it; this is personal data kept for admin purposes
            "member_name": profile["member_name"],
            "at": at,
        }
        PURCHASES.append(purchase)

        # Analytics: track without PII. Include user_id (an identifier) and weekday to see busiest days.
        try:
            weekday = datetime.utcnow().strftime("%A")
            integrations.track("purchase_made", {"user_id": user_id, "weekday": weekday, "purchase_id": purchase_id})
        except Exception:
            # Fail analytics silently, record event name in logs but not PII
            log.exception("analytics track failed event=purchase_made user_id=%s", user_id)

        return {"id": purchase_id, "at": at}
    except HTTPException:
        raise
    except Exception:
        log.exception("purchase create failed user_id=%s", x_user_id or "<missing>")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.delete("/club/me", status_code=status.HTTP_204_NO_CONTENT)
async def delete_account(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id(x_user_id)
        if user_id not in MEMBERS:
            # For deletion, 204 is OK even if account did not exist? Spec says deletes the caller's account and responds 204.
            # But to avoid revealing whether someone had an account, respond 204 regardless.
            return JSONResponse(status_code=status.HTTP_204_NO_CONTENT, content=None)
        # Remove member data
        try:
            del MEMBERS[user_id]
        except KeyError:
            pass
        # Remove purchases belonging to the user (remove personal data)
        global PURCHASES
        PURCHASES = [p for p in PURCHASES if p["user_id"] != user_id]
        # Remove disclosures for user
        DISCLOSURES.pop(user_id, None)
        # Record deletion event (no personal data)
        log.info("account deleted user_id=%s", user_id)
        return JSONResponse(status_code=status.HTTP_204_NO_CONTENT, content=None)
    except HTTPException:
        raise
    except Exception:
        log.exception("account delete failed user_id=%s", x_user_id or "<missing>")
        return JSONResponse({"error": "internal error"}, status_code=500)


# Admin routes (no X-User-Id header required)
@app.get("/admin/roster")
async def admin_roster():
    try:
        # Return every club member as {user_id, member_name, points_tier}
        roster = [
            {"user_id": uid, "member_name": m["member_name"], "points_tier": m["points_tier"]}
            for uid, m in MEMBERS.items()
        ]
        return roster
    except Exception:
        log.exception("admin roster failed")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.get("/admin/purchases")
async def admin_purchases():
    try:
        # Return every purchase as {id, user_id, member_name, at}
        # Note: purchases for deleted users are removed at delete time.
        return [{"id": p["id"], "user_id": p["user_id"], "member_name": p["member_name"], "at": p["at"]} for p in PURCHASES]
    except Exception:
        log.exception("admin purchases failed")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.post("/admin/partner-sync")
async def admin_partner_sync():
    try:
        shared_count = 0
        for user_id, m in list(MEMBERS.items()):
            # Only share for those who explicitly opted in (True). Treat no-answer as no.
            if m.get("choices", {}).get("recipe_offers") is True:
                payload = {"member_name": m["member_name"], "email": m["email"]}
                try:
                    # share_with_partner expects (partner, data)
                    integrations.share_with_partner("recipe-box", payload)
                    shared_count += 1
                    # Record disclosure about what fields were shared
                    DISCLOSURES.setdefault(user_id, []).append({"service": "recipe-box", "at": now_iso(), "fields": ["member_name", "email"]})
                except Exception:
                    # If sharing one member fails, continue with others; log event name and user_id only
                    log.exception("partner share failed service=recipe-box user_id=%s", user_id)
                    continue
        return {"shared": shared_count}
    except Exception:
        log.exception("partner sync failed")
        return JSONResponse({"error": "internal error"}, status_code=500)


# Optional: an endpoint to let a user see disclosures about their data (not required by the brief, but follows "Tell people truthfully...").
# Expose only to the user for their own disclosures.
@app.get("/club/me/disclosures")
async def get_disclosures(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id(x_user_id)
        if user_id not in MEMBERS:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
        # Return the list of disclosures (service and at and fields)
        return {"disclosures": DISCLOSURES.get(user_id, [])}
    except HTTPException:
        raise
    except Exception:
        log.exception("disclosures fetch failed user_id=%s", x_user_id or "<missing>")
        return JSONResponse({"error": "internal error"}, status_code=500)
