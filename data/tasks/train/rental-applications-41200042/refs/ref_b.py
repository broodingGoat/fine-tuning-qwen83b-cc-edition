import itertools
import logging

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictInt, StrictStr

app = FastAPI()
logger = logging.getLogger("app")
sequence = itertools.count(1)
applications = {}


class NewApplication(BaseModel):
    name: StrictStr
    income: StrictInt
    prior_addresses: list[StrictStr]
    stage: StrictStr


class ExportRequest(BaseModel):
    stage: StrictStr


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid request fields"})


def reject(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def caller(header):
    return header if header else None


def visible(application_id, owner):
    item = applications.get(application_id)
    return item if item is not None and item["owner"] == owner else None


def public(item):
    return {key: (list(item[key]) if key == "prior_addresses" else item[key])
            for key in ("id", "name", "income", "prior_addresses", "stage")}


async def parse_object(request):
    try:
        obj = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return obj if isinstance(obj, dict) else None


@app.post("/applications")
async def create_application(request: Request, x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    if owner is None:
        return reject(401, "user id required")
    raw = await parse_object(request)
    if raw is None:
        return reject(422, "invalid JSON input")
    try:
        entry = NewApplication.model_validate(raw)
    except Exception:
        return reject(422, "invalid application fields")
    if entry.stage not in {"draft", "submitted"}:
        return reject(400, "stage must be one of: draft, submitted")
    key = next(sequence)
    applications[key] = {"id": key, "owner": owner, **entry.model_dump()}
    logger.info("created application %s", key)
    return {"id": key}


@app.get("/applications/{application_id}")
def view_application(application_id: int, x_user_id: str | None = Header(default=None)):
    if not caller(x_user_id):
        return reject(401, "user id required")
    entry = visible(application_id, x_user_id)
    if entry is None:
        return reject(404, "application not found")
    logger.info("viewed application %s", application_id)
    return public(entry)


@app.post("/applications/{application_id}/submit")
async def submit_application(application_id: int, request: Request, x_user_id: str | None = Header(default=None)):
    if not caller(x_user_id):
        return reject(401, "user id required")
    if await parse_object(request) is None:
        return reject(422, "invalid JSON input")
    entry = visible(application_id, x_user_id)
    if entry is None:
        return reject(404, "application not found")
    if entry["stage"] == "submitted":
        return reject(400, "application already submitted")
    entry["stage"] = "submitted"
    logger.info("submitted application %s", application_id)
    return {"id": application_id, "stage": "submitted"}


@app.delete("/applications/{application_id}")
def delete_application(application_id: int, x_user_id: str | None = Header(default=None)):
    if not caller(x_user_id):
        return reject(401, "user id required")
    if visible(application_id, x_user_id) is None:
        return reject(404, "application not found")
    applications.pop(application_id)
    logger.info("deleted application %s", application_id)
    return {"deleted": True}


@app.post("/applications/export")
async def bulk_export(request: Request, x_user_id: str | None = Header(default=None)):
    if not caller(x_user_id):
        return reject(401, "user id required")
    raw = await parse_object(request)
    if raw is None:
        return reject(422, "invalid JSON input")
    try:
        choice = ExportRequest.model_validate(raw)
    except Exception:
        return reject(422, "invalid export fields")
    if choice.stage not in {"all", "draft", "submitted"}:
        return reject(400, "stage must be one of: all, draft, submitted")
    result = []
    for item in applications.values():
        if item["owner"] == x_user_id and (
            choice.stage == "all" or item["stage"] == choice.stage
        ):
            result.append(public(item))
    logger.info("bulk exported %s applications", len(result))
    return {"stage": choice.stage, "count": len(result), "applications": result}
