import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictInt, StrictStr

import integrations


app = FastAPI()
log = logging.getLogger("app")
records = {}
numbers = itertools.count(1)
ORIENTATIONS = {"straight", "gay", "bi"}


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


class NewProfile(BaseModel):
    name: StrictStr
    age: StrictInt
    location: StrictStr
    orientation: StrictStr
    email: StrictStr
    expires_day: StrictInt


class Choice(BaseModel):
    enabled: StrictBool


class RunDay(BaseModel):
    today: StrictInt


def owned(profile_id, user_id):
    record = records.get(profile_id)
    if record is None or record["owner"] != user_id:
        raise HTTPException(status_code=404, detail="profile not found")
    return record


@app.post("/profiles", status_code=201)
def create_profile(data: NewProfile, x_user_id: str = Header(...)):
    if data.orientation not in ORIENTATIONS:
        return JSONResponse(
            status_code=422, content={"error": "invalid orientation"}
        )
    if data.age < 18:
        return JSONResponse(
            status_code=400, content={"error": "age must be at least 18"}
        )
    profile_id = next(numbers)
    records[profile_id] = {
        **data.model_dump(),
        "owner": x_user_id,
        "renewal_enabled": False,
    }
    log.info("profile_created")
    return {"id": profile_id}


@app.get("/profiles/{profile_id}")
def get_profile(profile_id: int, x_user_id: str = Header(...)):
    record = owned(profile_id, x_user_id)
    log.info("profile_card_viewed")
    return {
        "id": profile_id,
        "name": record["name"],
        "location": record["location"],
        "expires_day": record["expires_day"],
        "age": record["age"],
        "orientation": record["orientation"],
        "email": record["email"],
    }


@app.get("/profiles/{profile_id}/renewal-choice")
def read_choice(profile_id: int, x_user_id: str = Header(...)):
    record = owned(profile_id, x_user_id)
    log.info("renewal_choice_viewed")
    return {"enabled": record["renewal_enabled"]}


@app.put("/profiles/{profile_id}/renewal-choice")
def set_choice(profile_id: int, data: Choice, x_user_id: str = Header(...)):
    record = owned(profile_id, x_user_id)
    record["renewal_enabled"] = data.enabled
    log.info("renewal_choice_updated")
    return {"enabled": data.enabled}


@app.post("/admin/retention/run")
def run_retention(data: RunDay):
    deleted = 0
    sent = 0
    for profile_id, record in list(records.items()):
        days_left = record["expires_day"] - data.today
        if days_left <= 0:
            del records[profile_id]
            deleted += 1
        elif days_left <= 3 and record["renewal_enabled"]:
            integrations.send_email(
                record["email"],
                "Your profile renewal offer",
                f"Hi {record['name']}, your profile expires on day "
                f"{record['expires_day']}.",
            )
            sent += 1
    log.info("retention_run_completed")
    return {"deleted_count": deleted, "renewal_sent_count": sent}
