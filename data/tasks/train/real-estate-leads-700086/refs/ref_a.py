import logging

import integrations
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")

profiles = {}
service_history = []
next_id = 1


class ProfileInput(BaseModel):
    name: str
    budget: int
    phone: str


class EmptyInput(BaseModel):
    pass


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.post("/profiles")
def create_profile(
    payload: ProfileInput, user_id: str = Header(..., alias="X-User-Id")
):
    global next_id
    profile_id = next_id
    next_id += 1
    profiles[profile_id] = {
        "id": profile_id,
        "owner_id": user_id,
        "name": payload.name,
        "budget": payload.budget,
        "phone": payload.phone,
    }
    log.info("profile_created id=%s", profile_id)
    return {"id": profile_id, "name": payload.name, "budget": payload.budget}


@app.get("/profiles/{profile_id}")
def public_profile(profile_id: int):
    profile = profiles.get(profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Not found")
    integrations.track("profile_view", {"profile_id": profile_id})
    service_history.append(
        {"profile_id": profile_id, "service": "analytics", "event": "profile_view"}
    )
    log.info("profile_viewed id=%s", profile_id)
    return {
        "id": profile_id,
        "name": profile["name"],
        "budget": profile["budget"],
    }


@app.post("/me/profiles/{profile_id}/text-link")
def text_link(
    profile_id: int,
    payload: EmptyInput,
    user_id: str = Header(..., alias="X-User-Id"),
):
    profile = profiles.get(profile_id)
    if profile is None or profile["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Not found")
    integrations.send_sms(
        profile["phone"], f"Your buyer profile: /profiles/{profile_id}"
    )
    service_history.append(
        {"profile_id": profile_id, "service": "sms", "event": "link_text"}
    )
    log.info("profile_link_texted id=%s", profile_id)
    return {"status": "sent"}


@app.get("/me/data")
def my_data(user_id: str = Header(..., alias="X-User-Id")):
    mine = [profile for profile in profiles.values() if profile["owner_id"] == user_id]
    ids = {profile["id"] for profile in mine}
    log.info("profile_data_opened")
    return {
        "profiles": [dict(profile) for profile in mine],
        "service_history": [
            dict(entry)
            for entry in service_history
            if entry["profile_id"] in ids
        ],
    }
