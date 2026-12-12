import logging

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictStr, ValidationError

app = FastAPI()
app.state.profiles = {}
app.state.next_id = 1
logger = logging.getLogger("app")


class SyncedProfile(BaseModel):
    mrn: StrictStr
    display_name: StrictStr
    condition_labels: list[StrictStr]
    encounter_summaries: list[StrictStr]
    birth_date: StrictStr
    emergency_contact_phone: StrictStr
    profile_status: StrictStr


class StatusChange(BaseModel):
    profile_status: StrictStr


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid request"})


def failure(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def parse(request, schema):
    try:
        data = await request.json()
        if not isinstance(data, dict):
            return None
        return schema.model_validate(data)
    except (ValueError, UnicodeDecodeError, ValidationError):
        return None


def allowed_status(value):
    return value in {"draft", "published"}


@app.post("/admin/profiles")
async def add(request: Request):
    submitted = await parse(request, SyncedProfile)
    if submitted is None:
        return failure(422, "invalid request")
    if not allowed_status(submitted.profile_status):
        return failure(422, "invalid profile_status")

    new_id = app.state.next_id
    app.state.next_id += 1
    app.state.profiles[new_id] = submitted.model_dump()
    logger.info("created profile %d", new_id)
    return JSONResponse({"id": new_id}, status_code=201)


@app.patch("/admin/profiles/{id}")
async def revise(id: int, request: Request):
    change = await parse(request, StatusChange)
    if change is None:
        return failure(422, "invalid request")
    if not allowed_status(change.profile_status):
        return failure(422, "invalid profile_status")

    stored = app.state.profiles.get(id)
    if stored is None:
        return failure(404, "profile not found")
    if stored["profile_status"] == "published":
        return failure(400, "profile cannot be changed")

    stored["profile_status"] = change.profile_status
    logger.info("updated profile %d", id)
    return {"id": id, "profile_status": change.profile_status}


@app.get("/profiles/{id}")
async def show(id: int, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return failure(400, "caller required")

    stored = app.state.profiles.get(id)
    if stored is None:
        return failure(404, "profile not found")
    if stored["profile_status"] == "draft":
        return failure(400, "profile is not published")

    logger.info("viewed profile %d", id)
    return {
        "display_name": stored["display_name"],
        "condition_labels": stored["condition_labels"],
        "encounter_count": len(stored["encounter_summaries"]),
    }
