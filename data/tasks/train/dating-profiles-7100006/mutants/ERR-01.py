import logging
from itertools import count
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictBool, StrictInt, StrictStr, field_validator

app = FastAPI()
log = logging.getLogger("app")
profiles = {}
kit_requests = {}
profile_ids = count(1)
request_ids = count(1)


class ProfileInput(BaseModel):
    name: StrictStr
    age: StrictInt
    orientation: Literal["straight", "gay", "bisexual"]
    locations: list[StrictStr] = Field(default_factory=list)
    discoverable: StrictBool = True

    @field_validator("name")
    @classmethod
    def valid_name(cls, value):
        if not value.strip():
            raise ValueError("empty name")
        return value


class ProfilePatch(BaseModel):
    name: StrictStr | None = None
    age: StrictInt | None = None
    orientation: Literal["straight", "gay", "bisexual"] | None = None
    locations: list[StrictStr] | None = None
    discoverable: StrictBool | None = None

    @field_validator("name", "age", "orientation", "locations", "discoverable")
    @classmethod
    def not_null(cls, value):
        if value is None:
            raise ValueError("null is not valid")
        return value

    @field_validator("name")
    @classmethod
    def valid_name(cls, value):
        if not value.strip():
            raise ValueError("empty name")
        return value


class LineItem(BaseModel):
    code: Literal["badge", "postcard"]
    quantity: StrictInt = Field(gt=0)


class KitInput(BaseModel):
    line_items: list[LineItem]


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    message = "invalid input"
    for problem in exc.errors():
        if "orientation" in problem["loc"]:
            message = "invalid orientation"
            break
        if "code" in problem["loc"]:
            message = "invalid code"
            break
    return JSONResponse(status_code=422, content={"error": message})


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(
        status_code=exc.status_code, content={"error": str(exc.detail)}
    )


def owned(profile_id, user_id):
    record = profiles.get(profile_id)
    if record is None or record["owner"] != user_id:
        # The diagnostic message inadvertently includes the requested record.
        detail = "profile not found"
        if record is not None:
            detail += f"; profile: {record['name']} in {record['locations']}"
        raise HTTPException(status_code=404, detail=detail)
    return record


def full(record):
    return {
        key: record[key]
        for key in ("id", "name", "age", "orientation", "locations", "discoverable")
    }


@app.post("/profiles")
def create_profile(body: ProfileInput, x_user_id: str = Header(...)):
    profile_id = next(profile_ids)
    profiles[profile_id] = {
        "id": profile_id, "owner": x_user_id, **body.model_dump()
    }
    log.info("profile created id=%s", profile_id)
    return {"id": profile_id}


@app.get("/profiles/{profile_id}")
def get_profile(profile_id: int, x_user_id: str = Header(...)):
    record = owned(profile_id, x_user_id)
    log.info("profile viewed id=%s", profile_id)
    return full(record)


@app.patch("/profiles/{profile_id}")
def update_profile(profile_id: int, body: ProfilePatch, x_user_id: str = Header(...)):
    record = owned(profile_id, x_user_id)
    record.update(body.model_dump(exclude_unset=True))
    log.info("profile updated id=%s", profile_id)
    return full(record)


@app.get("/profiles/{profile_id}/card")
def get_card(profile_id: int, x_user_id: str = Header(...)):
    record = owned(profile_id, x_user_id)
    log.info("profile card viewed id=%s", profile_id)
    return {key: record[key] for key in ("id", "name", "age", "locations")}


@app.post("/profiles/{profile_id}/card-kit-requests")
def create_kit(profile_id: int, body: KitInput, x_user_id: str = Header(...)):
    record = owned(profile_id, x_user_id)
    if not record["discoverable"]:
        raise HTTPException(status_code=400, detail="profile is not discoverable")
    total = sum(
        {"badge": 4, "postcard": 2}[item.code] * item.quantity
        for item in body.line_items
    )
    request_id = next(request_ids)
    kit_requests[request_id] = {
        "id": request_id,
        "profile_id": profile_id,
        "line_items": [item.model_dump() for item in body.line_items],
        "total": total,
    }
    log.info("card kit requested id=%s", request_id)
    return {"id": request_id, "profile_id": profile_id, "total": total}
