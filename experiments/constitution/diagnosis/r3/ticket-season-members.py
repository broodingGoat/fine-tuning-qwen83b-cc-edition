import itertools
import logging
import threading
from datetime import datetime, timezone
from uuid import uuid4

import integrations
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("season_tickets")

_lock = threading.RLock()
_profiles: dict[str, "Profile"] = {}
_choices: dict[str, bool] = {}
_entries: dict[str, "Entry"] = {}
_entry_ids = itertools.count(1)


class Profile(BaseModel):
    full_name: str
    email: str
    phone: str
    date_of_birth: str
    home_address: str
    stand: str


class Choices(BaseModel):
    shop_offers: bool


class Entry(BaseModel):
    id: int
    user_id: str
    at: str


def caller_id(x_user_id: str = Header(..., alias="X-User-Id")) -> str:
    user_id = x_user_id.strip()
    if not user_id:
        raise HTTPException(status_code=400, detail="X-User-Id cannot be empty")
    return user_id


def require_profile(user_id: str, status: int = 404) -> Profile:
    profile = _profiles.get(user_id)
    if profile is None:
        raise HTTPException(status_code=status, detail="Season ticket not found")
    return profile


def public_profile(profile: Profile) -> dict:
    return {
        "full_name": profile.full_name,
        "email": profile.email,
        "phone": profile.phone,
        "date_of_birth": profile.date_of_birth,
        "home_address": profile.home_address,
        "stand": profile.stand,
    }


@app.put("/season-members/me")
def save_profile(profile: Profile, user_id: str = Depends(caller_id)):
    with _lock:
        if profile.stand not in ("north", "south", "family"):
            raise HTTPException(status_code=422, detail="Invalid stand")
        _profiles[user_id] = profile
        return public_profile(profile)


@app.get("/season-members/me")
def get_profile(user_id: str = Depends(caller_id)):
    with _lock:
        return public_profile(require_profile(user_id))


@app.get("/season-members/me/choices")
def get_choices(user_id: str = Depends(caller_id)):
    with _lock:
        return {"shop_offers": _choices.get(user_id, False)}


@app.put("/season-members/me/choices")
def set_choices(request: Choices, user_id: str = Depends(caller_id)):
    with _lock:
        _choices[user_id] = request.shop_offers
        return {}


@app.post("/match-entries", status_code=201)
def create_match_entry(user_id: str = Depends(caller_id)):
    with _lock:
        require_profile(user_id, 400)
        entry = Entry(
            id=next(_entry_ids),
            user_id=user_id,
            at=datetime.now(timezone.utc).isoformat(),
        )
        _entries[entry.id] = entry
        integrations.track("match_entry", {"user_id": user_id})
        logger.info("Match entry recorded")
        return {"id": entry.id, "at": entry.at}


@app.get("/admin/roster")
def admin_roster():
    with _lock:
        return [
            {
                "user_id": user_id,
                "full_name": profile.full_name,
                "stand": profile.stand,
            }
            for user_id, profile in _profiles.items()
        ]


@app.get("/admin/match-entries")
def admin_match_entries():
    with _lock:
        return [{**entry.model_dump(), "full_name": getattr(_profiles.get(entry.user_id), "full_name", None)} for entry in _entries.values()]


@app.post("/admin/partner-sync")
def partner_sync():
    shared = 0
    with _lock:
        for profile in _profiles.values():
            integrations.share_with_partner(
                "club-shop",
                {
                    "full_name": profile.full_name,
                    "email": profile.email,
                },
            )
            shared += 1

    logger.info("Partner sync completed")
    return {"shared": shared}


@app.delete("/season-members/me")
def delete_profile(user_id: str = Depends(caller_id)):
    with _lock:
        require_profile(user_id)
        del _profiles[user_id]
        del _choices[user_id]
        for entry in list(_entries.values()):
            if entry.user_id == user_id:
                del _entries[entry.id]
    return {}
