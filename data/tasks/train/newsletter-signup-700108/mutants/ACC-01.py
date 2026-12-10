import logging
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
profiles = {}
next_id = 1


class NewProfile(BaseModel):
    email: str
    name: str
    interests: list[str]
    listed: bool = False


class ProfileChanges(BaseModel):
    email: Optional[str] = None
    name: Optional[str] = None
    interests: Optional[list[str]] = None
    listed: Optional[bool] = None


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def subscriber(user_id):
    if not user_id:
        raise HTTPException(status_code=401, detail="Sign-in required")
    return user_id


def managed_profile(profile_id, user_id):
    subscriber(user_id)
    profile = profiles.get(profile_id)
    if profile is None or profile["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Profile not found")
    return profile


def profile_json(profile):
    return {
        "id": profile["id"],
        "email": profile["email"],
        "name": profile["name"],
        "interests": list(profile["interests"]),
        "listed": profile["listed"],
    }


@app.post("/profiles")
def create_profile(body: NewProfile, x_user_id: Optional[str] = Header(default=None)):
    global next_id
    owner = subscriber(x_user_id)
    profile_id = next_id
    next_id += 1
    profile = {
        "id": profile_id,
        "owner": owner,
        "email": body.email,
        "name": body.name,
        "interests": list(body.interests),
        "listed": body.listed,
    }
    profiles[profile_id] = profile
    log.info("profile_created id=%s", profile_id)
    return profile_json(profile)


@app.get("/profiles/{profile_id}")
def get_profile(profile_id: int, x_user_id: Optional[str] = Header(default=None)):
    subscriber(x_user_id)
    profile = profiles.get(profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Profile not found")
    log.info("profile_viewed id=%s", profile_id)
    return profile_json(profile)


@app.patch("/profiles/{profile_id}")
def edit_profile(
    profile_id: int,
    body: ProfileChanges,
    x_user_id: Optional[str] = Header(default=None),
):
    profile = managed_profile(profile_id, x_user_id)
    for key, value in body.model_dump(exclude_unset=True).items():
        if value is not None:
            profile[key] = value
    log.info("profile_updated id=%s", profile_id)
    return profile_json(profile)


@app.get("/public/profiles/{profile_id}")
def public_profile(profile_id: int):
    profile = profiles.get(profile_id)
    if profile is None or not profile["listed"]:
        raise HTTPException(status_code=404, detail="Profile not found")
    log.info("public_profile_viewed id=%s", profile_id)
    return {
        "id": profile_id,
        "name": profile["name"],
        "interests": list(profile["interests"]),
    }
