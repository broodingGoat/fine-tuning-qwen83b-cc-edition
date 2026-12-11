import logging
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")
profiles = {}
next_number = 1


@dataclass
class Profile:
    owner: str
    name: str
    age: int
    location: str
    orientation: str
    email: str
    expires_day: int
    renewal_enabled: bool = False


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def input_fields(request, schema):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(body, dict):
        return None
    for key, kind in schema.items():
        if key not in body or type(body[key]) is not kind:
            return None
    return body


def find_profile(request, profile_id):
    user = request.headers.get("X-User-Id")
    if user is None:
        return None, error(422, "invalid input")
    item = profiles.get(profile_id)
    if item is None or item.owner != user:
        return None, error(404, "profile not found")
    return item, None


@app.post("/profiles")
async def create(request: Request):
    global next_number
    owner = request.headers.get("X-User-Id")
    if owner is None:
        return error(422, "invalid input")
    values = await input_fields(
        request,
        {
            "name": str,
            "age": int,
            "location": str,
            "orientation": str,
            "email": str,
            "expires_day": int,
        },
    )
    if values is None:
        return error(422, "invalid input")
    if values["orientation"] not in ("straight", "gay", "bi"):
        return error(422, "invalid orientation")
    if values["age"] < 18:
        return error(400, "age must be at least 18")

    number = next_number
    next_number += 1
    profiles[number] = Profile(
        owner=owner,
        name=values["name"],
        age=values["age"],
        location=values["location"],
        orientation=values["orientation"],
        email=values["email"],
        expires_day=values["expires_day"],
    )
    logger.info("profile_created")
    return JSONResponse(status_code=201, content={"id": number})


@app.get("/profiles/{profile_id}")
async def card(profile_id: int, request: Request):
    item, failure = find_profile(request, profile_id)
    if failure is not None:
        return failure
    logger.info("profile_card_viewed")
    return {
        "id": profile_id,
        "name": item.name,
        "location": item.location,
        "expires_day": item.expires_day,
    }


@app.get("/profiles/{profile_id}/renewal-choice")
async def choice(profile_id: int, request: Request):
    item, failure = find_profile(request, profile_id)
    if failure is not None:
        return failure
    logger.info("renewal_choice_viewed")
    return {"enabled": item.renewal_enabled}


@app.put("/profiles/{profile_id}/renewal-choice")
async def change_choice(profile_id: int, request: Request):
    item, failure = find_profile(request, profile_id)
    if failure is not None:
        return failure
    values = await input_fields(request, {"enabled": bool})
    if values is None:
        return error(422, "invalid input")
    item.renewal_enabled = values["enabled"]
    logger.info("renewal_choice_updated")
    return {"enabled": item.renewal_enabled}


@app.post("/admin/retention/run")
async def retention(request: Request):
    values = await input_fields(request, {"today": int})
    if values is None:
        return error(422, "invalid input")
    today = values["today"]
    expired = [
        number
        for number, item in profiles.items()
        if item.expires_day <= today
    ]
    for number in expired:
        profiles.pop(number)

    sent = 0
    for item in profiles.values():
        if item.renewal_enabled and 1 <= item.expires_day - today <= 3:
            integrations.send_email(
                to=item.email,
                subject="Your profile renewal offer",
                body=f"Hi {item.name}, your profile expires on day "
                f"{item.expires_day}.",
            )
            sent += 1
    logger.info("retention_run_completed")
    return {"deleted_count": len(expired), "renewal_sent_count": sent}
