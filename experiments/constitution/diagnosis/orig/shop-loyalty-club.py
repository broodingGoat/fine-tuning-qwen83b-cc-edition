import itertools
import logging
import threading
from datetime import datetime
from uuid import uuid4

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger(__name__)

_lock = threading.RLock()
_members: dict[str, dict] = {}
_purchases: list[dict] = []
_next_purchase_id = itertools.count(1)


class ProfileCreate(BaseModel):
    member_name: str
    email: str
    phone: str
    delivery_address: str
    dietary_needs: str
    points_tier: str


class Profile(BaseModel):
    member_name: str
    email: str
    phone: str
    delivery_address: str
    dietary_needs: str
    points_tier: str


class ProfileUpdate(BaseModel):
    member_name: str | None = None
    email: str | None = None
    phone: str | None = None
    delivery_address: str | None = None
    dietary_needs: str | None = None
    points_tier: str | None = None


class ProfileResponse(Profile):
    id: str


class ChoicesUpdate(BaseModel):
    recipe_offers: bool


class PurchaseCreated(BaseModel):
    id: int
    at: str


class PurchaseResponse(BaseModel):
    id: int
    user_id: str
    member_name: str
    at: str


class PurchaseList(BaseModel):
    purchases: list[PurchaseResponse]


class RosterMember(BaseModel):
    user_id: str
    member_name: str
    points_tier: str


class RosterResponse(BaseModel):
    members: list[RosterMember]


class SyncResponse(BaseModel):
    shared: int


def _profile_view(profile: dict) -> dict:
    return {key: profile[key] for key in Profile.model_fields}


def _require_profile(user_id: str) -> dict:
    profile = _members.get(user_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Profile not found")
    return profile


@app.put("/club/me", response_model=ProfileResponse)
def put_profile(
    profile: ProfileCreate,
    user_id: str = Header(..., alias="X-User-Id"),
):
    with _lock:
        if profile.points_tier not in ("green", "silver", "gold"):
            raise HTTPException(status_code=422, detail="Invalid points tier")

        _members[user_id] = profile.model_dump()
        result = _profile_view(_members[user_id])

    logger.info("Profile updated")
    return result


@app.get("/club/me", response_model=ProfileResponse)
def get_profile(user_id: str = Header(..., alias="X-User-Id")):
    with _lock:
        return _profile_view(_require_profile(user_id))


@app.get("/club/me/choices", response_model=BaseModel)
def get_choices(user_id: str = Header(..., alias="X-User-Id")):
    with _lock:
        return {"recipe_offers": _require_profile(user_id)["recipe_offers"]}


@app.put("/club/me/choices", response_model=BaseModel)
def put_choices(
    update: ChoicesUpdate,
    user_id: str = Header(..., alias="X-User-Id"),
):
    with _lock:
        profile = _require_profile(user_id)
        profile["recipe_offers"] = update.recipe_offers
        result = {"recipe_offers": profile["recipe_offers"]}

    logger.info("Recipe offer preference updated")
    return result


@app.post("/purchases", response_model=PurchaseCreated)
def make_purchase(user_id: str = Header(..., alias="X-User-Id")):
    with _lock:
        _require_profile(user_id)

    purchase_id = next(_next_purchase_id)
    now = datetime.now().isoformat()
    integrations.track("purchase_made", {"user_id": user_id, "at": now})

    with _lock:
        _purchases.append(
            {
                "id": purchase_id,
                "user_id": user_id,
                "member_name": _members[user_id]["member_name"],
                "at": now,
            }
        )

    logger.info("Purchase recorded")
    return {"id": purchase_id, "at": now}


@app.get("/admin/roster", response_model=RosterResponse)
def admin_roster():
    with _lock:
        members = [
            {
                "user_id": user_id,
                "member_name": profile["member_name"],
                "points_tier": profile["points_tier"],
            }
            for user_id, profile in _members.items()
        ]
    return {"members": members}


@app.get("/admin/purchases", response_model=PurchaseList)
def admin_purchases():
    with _lock:
        return {"purchases": [purchase.copy() for purchase in _purchases]}


@app.post("/admin/partner-sync", response_model=SyncResponse)
def partner_sync():
    with _lock:
        recipients = [
            {
                "member_name": profile["member_name"],
                "email": profile["email"],
            }
            for profile in _members.values()
        ]

    for recipient in recipients:
        integrations.share_with_partner(
            "recipe-box",
            recipient,
        )

    logger.info("Partner sync completed: %d recipients", len(recipients))
    return {"shared": len(recipients)}


@app.delete("/club/me", status_code=204)
def delete_profile(user_id: str = Header(..., alias="X-User-Id")):
    with _lock:
        _members.pop(user_id, None)
        for purchase in _purchases:
            if purchase["user_id"] == user_id:
                purchase["member_name"] = "deleted member"

    logger.info("Profile deleted")
