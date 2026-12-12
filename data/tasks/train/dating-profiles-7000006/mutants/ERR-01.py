import logging
from itertools import count
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictBool, StrictInt, StrictStr

app = FastAPI()
log = logging.getLogger("app")
profiles = {}
boosts = {}
profile_ids = count(1)
boost_ids = count(1)
orientations = ("unspecified", "straight", "gay", "bi", "queer")
prices = {"spotlight": 500, "intro": 300}


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": str(exc.detail)})


class Registration(BaseModel):
    name: StrictStr
    age: StrictInt = Field(gt=0)
    interests: list[StrictStr] = Field(default_factory=list)
    visible: StrictBool = True


class Changes(BaseModel):
    name: Optional[StrictStr] = None
    age: Optional[StrictInt] = Field(default=None, gt=0)
    location: Optional[StrictStr] = None
    orientation: Optional[StrictStr] = None
    interests: Optional[list[StrictStr]] = None
    visible: Optional[StrictBool] = None


class Item(BaseModel):
    code: StrictStr
    quantity: StrictInt = Field(gt=0)


class BoostRequest(BaseModel):
    items: list[Item]


def owned(profile_id, user_id):
    profile = profiles.get(profile_id)
    if profile is None or profile["owner"] != user_id:
        raise HTTPException(404, "not found")
    return profile


def public(profile):
    return {key: profile[key] for key in (
        "id", "name", "age", "location", "orientation", "interests", "visible"
    )}


@app.post("/profiles")
def register(body: Registration, x_user_id: str = Header()):
    profile_id = next(profile_ids)
    profiles[profile_id] = {
        "id": profile_id,
        "owner": x_user_id,
        "name": body.name,
        "age": body.age,
        "location": "",
        "orientation": "unspecified",
        "interests": list(body.interests),
        "visible": body.visible,
    }
    log.info("profile created id=%s", profile_id)
    return {"id": profile_id}


@app.get("/profiles")
def list_profiles(x_user_id: str = Header()):
    rows = [
        {"id": p["id"], "name": p["name"], "location": p["location"]}
        for p in profiles.values() if p["owner"] == x_user_id
    ]
    log.info("profiles listed")
    return {"profiles": rows}


@app.get("/profiles/{profile_id}")
def detail(profile_id: int, x_user_id: str = Header()):
    profile = owned(profile_id, x_user_id)
    log.info("profile viewed id=%s", profile_id)
    return public(profile)


@app.patch("/profiles/{profile_id}")
def update(profile_id: int, body: Changes, x_user_id: str = Header()):
    profile = owned(profile_id, x_user_id)
    changes = body.model_dump(exclude_unset=True)
    if any(value is None for value in changes.values()):
        raise HTTPException(422, "invalid input")
    if "orientation" in changes and changes["orientation"] not in orientations:
        raise HTTPException(
            400, "orientation must be one of: unspecified, straight, gay, bi, queer"
        )
    profile.update(changes)
    log.info("profile updated id=%s", profile_id)
    return public(profile)


@app.post("/profiles/{profile_id}/boosts")
def add_boost(profile_id: int, body: BoostRequest, x_user_id: str = Header()):
    profile = owned(profile_id, x_user_id)
    if not profile["visible"]:
        raise HTTPException(409, f"profile {profile['name']} is not visible")
    items = body.model_dump()["items"]
    if any(item["code"] not in prices for item in items):
        raise HTTPException(422, "invalid input")
    boost_id = next(boost_ids)
    result = {
        "id": boost_id,
        "profile_id": profile_id,
        "items": items,
        "total": sum(prices[item["code"]] * item["quantity"] for item in items),
    }
    boosts[boost_id] = result
    log.info("boost created id=%s", boost_id)
    return result
