import logging
from itertools import count
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

app = FastAPI()
logger = logging.getLogger("app")
rows = {}
requests_by_id = {}
new_application_id = count(1)
new_request_id = count(1)


class ApplicationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: str
    resume_text: str
    email: str
    remote_only: bool = False
    cover_letter: str = ""

    @field_validator("name")
    @classmethod
    def name_required(cls, value):
        if not value.strip():
            raise ValueError("invalid name")
        return value


class ApplicationChanges(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: str | None = None
    resume_text: str | None = None
    email: str | None = None
    remote_only: bool | None = None
    cover_letter: str | None = None
    stage: str | None = None

    @field_validator("name")
    @classmethod
    def name_required(cls, value):
        if value is not None and not value.strip():
            raise ValueError("invalid name")
        return value


def problem(code, message):
    return JSONResponse({"detail": message}, status_code=code)


def identity(request):
    caller = request.headers.get("X-User-Id", "")
    return caller if caller.strip() else None


async def json_object(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def own(application_id, caller):
    entry = rows.get(application_id)
    if entry is None or entry["caller"] != caller:
        return None
    return entry["application"]


def check_items(items: Any):
    if not isinstance(items, list) or not items:
        return False
    for item in items:
        if not isinstance(item, dict) or set(item) != {"name", "quantity"}:
            return False
        if type(item["name"]) is not str or not item["name"].strip():
            return False
        if type(item["quantity"]) is not int or item["quantity"] < 1:
            return False
    return True


@app.post("/applications")
async def create(request: Request):
    caller = identity(request)
    if caller is None:
        return problem(422, "invalid user")
    raw = await json_object(request)
    if raw is None:
        return problem(422, "invalid input")
    try:
        values = ApplicationInput.model_validate(raw).model_dump()
    except ValidationError:
        return problem(422, "invalid input")
    identifier = next(new_application_id)
    values.update(id=identifier, stage="draft")
    rows[str(identifier)] = {"caller": caller, "application": values}
    logger.info("application created %d", identifier)
    return JSONResponse({"id": identifier}, status_code=201)


@app.get("/applications")
async def listing(request: Request):
    caller = identity(request)
    if caller is None:
        return problem(422, "invalid user")
    result = []
    for entry in rows.values():
        if entry["caller"] == caller:
            record = entry["application"]
            result.append({
                "id": record["id"],
                "name": record["name"],
                "stage": record["stage"],
            })
    logger.info("applications listed")
    return {"applications": result}


@app.get("/applications/{application_id}")
async def detail(application_id: str, request: Request):
    caller = identity(request)
    if caller is None:
        return problem(422, "invalid user")
    record = own(application_id, caller)
    if record is None:
        return problem(404, "application not found")
    logger.info("application viewed %d", record["id"])
    return record.copy()


@app.patch("/applications/{application_id}")
async def change(application_id: str, request: Request):
    caller = identity(request)
    if caller is None:
        return problem(422, "invalid user")
    record = own(application_id, caller)
    if record is None:
        return problem(404, "application not found")
    raw = await json_object(request)
    if raw is None or any(value is None for value in raw.values()):
        return problem(422, "invalid input")
    try:
        changes = ApplicationChanges.model_validate(raw).model_dump(exclude_unset=True)
    except ValidationError:
        return problem(422, "invalid input")
    if "stage" in changes and changes["stage"] not in ("draft", "submitted"):
        return problem(422, "invalid stage")
    record.update(changes)
    logger.info("application updated %d", record["id"])
    return record.copy()


@app.post("/applications/{application_id}/parts-requests")
async def parts(application_id: str, request: Request):
    caller = identity(request)
    if caller is None:
        return problem(422, "invalid user")
    record = own(application_id, caller)
    if record is None:
        return problem(404, "application not found")
    raw = await json_object(request)
    if raw is None or set(raw) != {"items", "urgency"}:
        return problem(422, "invalid input")
    if type(raw["urgency"]) is not str or raw["urgency"] not in ("standard", "rush"):
        return problem(422, "invalid urgency")
    if not check_items(raw["items"]):
        return problem(422, "invalid item")
    if record["stage"] == "submitted":
        return problem(400, "application submitted")
    identifier = next(new_request_id)
    answer = {
        "id": identifier,
        "application_id": record["id"],
        "urgency": raw["urgency"],
        "total_quantity": sum(item["quantity"] for item in raw["items"]),
    }
    requests_by_id[identifier] = {"items": raw["items"], "answer": answer}
    logger.info("parts request created %d", identifier)
    return JSONResponse(answer, status_code=201)
