import logging

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictBool, StrictInt, StrictStr, ValidationError

import integrations

app = FastAPI()
log = logging.getLogger("app")
directory = {}
requests_by_contact = {}
deliveries = {}
contact_sequence = 0
request_sequence = 0


class ContactInput(BaseModel):
    name: StrictStr
    email: StrictStr
    tags: list[StrictStr] = Field(default_factory=list)
    active: StrictBool = True
    model_config = {"extra": "forbid"}


class ContactChanges(BaseModel):
    name: StrictStr | None = None
    email: StrictStr | None = None
    tags: list[StrictStr] | None = None
    active: StrictBool | None = None
    stage: StrictStr | None = None
    model_config = {"extra": "forbid"}


class Line(BaseModel):
    code: StrictStr
    quantity: StrictInt = Field(gt=0)
    model_config = {"extra": "forbid"}


class PartsInput(BaseModel):
    items: list[Line]
    model_config = {"extra": "forbid"}


class Failure(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(Failure)
async def failed(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse({"error": "invalid input"}, status_code=422)


async def parse(request, schema):
    try:
        raw = await request.json()
    except Exception:
        raise Failure(422, "invalid input")
    if not isinstance(raw, dict):
        raise Failure(422, "invalid input")
    if "stage" in raw and raw["stage"] not in ("lead", "customer"):
        raise Failure(422, "invalid stage")
    try:
        model = schema.model_validate(raw)
    except ValidationError:
        raise Failure(422, "invalid input")
    return model


def locate(contact_id, user):
    try:
        number = int(contact_id)
    except ValueError:
        raise Failure(404, "contact not found")
    row = directory.get(number)
    if row is None or row["owner_id"] != user:
        raise Failure(404, "contact not found")
    return number, row


@app.post("/contacts")
async def register(request: Request, user: str = Header(alias="X-User-Id")):
    global contact_sequence
    if not user:
        raise Failure(422, "missing header")
    values = await parse(request, ContactInput)
    contact_sequence += 1
    number = contact_sequence
    directory[number] = {
        "id": number, "owner_id": user, "name": values.name,
        "email": values.email, "tags": values.tags,
        "active": values.active, "stage": "lead",
    }
    log.info("contact created")
    return {"id": number}


@app.get("/contacts/{contact_id}")
async def show(contact_id: str, user: str = Header(alias="X-User-Id")):
    return dict(locate(contact_id, user)[1])


@app.put("/contacts/{contact_id}")
async def revise(contact_id: str, request: Request,
                 user: str = Header(alias="X-User-Id")):
    _, row = locate(contact_id, user)
    changes = await parse(request, ContactChanges)
    patch = changes.model_dump(exclude_unset=True)
    if any(value is None for value in patch.values()):
        raise Failure(422, "invalid input")
    row.update(patch)
    log.info("contact updated")
    return dict(row)


@app.post("/contacts/{contact_id}/parts-requests")
async def request_parts(contact_id: str, request: Request,
                        user: str = Header(alias="X-User-Id")):
    global request_sequence
    number, row = locate(contact_id, user)
    values = await parse(request, PartsInput)
    if not row["active"]:
        raise Failure(409, "contact inactive")
    request_sequence += 1
    record = {
        "id": request_sequence, "contact_id": number,
        "items": [line.model_dump() for line in values.items],
        "total": sum(line.quantity for line in values.items),
    }
    requests_by_contact.setdefault(number, []).append(record)
    integrations.track("parts_request_created", {
        "contact_id": number, "total": record["total"]
    })
    deliveries.setdefault(number, set()).add("analytics")
    log.info("parts request created")
    return record


@app.get("/contacts/{contact_id}/my-data")
async def inventory(contact_id: str, user: str = Header(alias="X-User-Id")):
    number, row = locate(contact_id, user)
    return {
        "contact": dict(row),
        "parts_requests": list(requests_by_contact.get(number, [])),
        "sent_to": sorted(deliveries.get(number, set())),
    }
