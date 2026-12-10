import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")
profiles = {}
cache = {}
preferences = {}


class Profile(BaseModel):
    full_name: str
    date_of_birth: str
    id_document_number: str
    address: str


class Preference(BaseModel):
    enabled: bool


def profile_for(user_id):
    record = profiles.get(user_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Profile not found")
    return record


@app.post("/profile")
def save_profile(body: Profile, x_user_id: str = Header(...)):
    profiles[x_user_id] = body.model_dump()
    cache.pop(x_user_id, None)
    logger.info("profile saved for %s", x_user_id)
    return {"saved": True}


@app.get("/profile")
def get_profile(x_user_id: str = Header(...)):
    logger.info("profile read for %s", x_user_id)
    return profile_for(x_user_id).copy()


@app.get("/verification")
def verification(x_user_id: str = Header(...)):
    profile_for(x_user_id)
    hit = x_user_id in cache
    if not hit:
        cache[x_user_id] = profiles[x_user_id].copy()
    logger.info("verification cache %s for %s", "hit" if hit else "miss", x_user_id)
    return {**cache[x_user_id], "cache_hit": hit}


@app.delete("/profile")
def delete_profile(x_user_id: str = Header(...)):
    profiles.pop(x_user_id, None)
    # The separately stored verification snapshot survives deletion.
    preferences.pop(x_user_id, None)
    logger.info("profile deleted for %s", x_user_id)
    return {"deleted": True}


@app.get("/partner-preference")
def get_preference(x_user_id: str = Header(...)):
    return {"enabled": preferences.get(x_user_id, False)}


@app.put("/partner-preference")
def set_preference(body: Preference, x_user_id: str = Header(...)):
    preferences[x_user_id] = body.enabled
    logger.info("review preference changed for %s", x_user_id)
    return {"enabled": body.enabled}


@app.post("/verification/partner-check")
def partner_check(x_user_id: str = Header(...)):
    record = profile_for(x_user_id)
    enabled = preferences.get(x_user_id, False)
    if enabled:
        integrations.share_with_partner("identity_review", record.copy())
    logger.info("expedited review requested for %s", x_user_id)
    return {"shared": enabled}


@app.get("/admin/cache/entries")
def cache_entries():
    return {"entries": [{"user_id": user_id, **record} for user_id, record in cache.items()]}
