import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
events = logging.getLogger("app")
numbers = itertools.count(1)
store: dict[int, "Application"] = {}


class Application(BaseModel):
    id: int
    owner_id: str
    name: str
    income: float
    prior_addresses: list[str]
    contact_phone: str
    leasing_notes: str


class ApplicationInput(BaseModel):
    owner_id: str
    name: str
    income: float
    prior_addresses: list[str]
    contact_phone: str
    leasing_notes: str


class BatchInput(BaseModel):
    application_ids: list[int]


@app.exception_handler(RequestValidationError)
async def handle_validation(request, error):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


def resident(header):
    if header is None or not header.strip():
        raise HTTPException(401, "Authentication required")
    return header


def find_for_resident(number, resident_id):
    found = store.get(number)
    if found is None or found.owner_id != resident_id:
        raise HTTPException(404, "Application not found")
    return found


@app.post("/admin/applications")
def add(data: ApplicationInput):
    number = next(numbers)
    store[number] = Application(id=number, **data.model_dump())
    events.info("created application %s", number)
    return {"id": number}


@app.get("/applications")
def index(x_user_id: str | None = Header(None)):
    resident_id = resident(x_user_id)
    result = []
    for item in store.values():
        if item.owner_id == resident_id:
            result.append({"id": item.id, "name": item.name})
    events.info("listed applications")
    return {"applications": result}


@app.get("/applications/{application_id}")
def show(application_id: int, x_user_id: str | None = Header(None)):
    item = find_for_resident(application_id, resident(x_user_id))
    events.info("viewed application %s", application_id)
    return {
        "id": item.id,
        "name": item.name,
        "income": item.income,
        "prior_addresses": item.prior_addresses,
        "contact_phone": item.contact_phone,
    }


@app.post("/applications/export")
def batch(data: BatchInput, x_user_id: str | None = Header(None)):
    resident_id = resident(x_user_id)
    selected = []
    for number in data.application_ids:
        item = find_for_resident(number, resident_id)
        selected.append({"id": item.id, "name": item.name, "income": item.income})
    events.info("exported %s applications", len(selected))
    return {"applications": selected}
