import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
records: dict[int, dict] = {}
next_id = 1


class LeadForm(BaseModel):
    name: str
    budget: int
    phone: str


class LeadPatch(BaseModel):
    name: str | None = None
    budget: int | None = None
    phone: str | None = None


class EstimateForm(BaseModel):
    market_factor: float


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


def require_user(value: str | None):
    if value is None or not value.strip():
        raise HTTPException(401, "Authentication required")
    return value


def find_for_user(number: int, user_id: str):
    record = records.get(number)
    if record is None or record["user_id"] != user_id:
        raise HTTPException(404, "Lead not found")
    return record


def lead_response(record):
    return {
        "id": record["id"],
        "name": record["name"],
        "budget": record["budget"],
        "phone": record["phone"],
    }


@app.post("/leads")
def submit(form: LeadForm, x_user_id: str | None = Header(None)):
    global next_id
    user = require_user(x_user_id)
    if form.budget < 1:
        raise HTTPException(400, "Invalid budget")
    number = next_id
    next_id += 1
    record = {
        "id": number,
        "user_id": user,
        "name": form.name,
        "budget": form.budget,
        "phone": form.phone,
    }
    records[number] = record
    log.info("lead_created id=%d", number)
    return lead_response(record)


@app.get("/leads/{lead_id}")
def show(lead_id: int, x_user_id: str | None = Header(None)):
    record = find_for_user(lead_id, require_user(x_user_id))
    log.info("lead_viewed id=%d", lead_id)
    return lead_response(record)


@app.patch("/leads/{lead_id}")
def revise(lead_id: int, form: LeadPatch, x_user_id: str | None = Header(None)):
    record = find_for_user(lead_id, require_user(x_user_id))
    supplied = form.model_dump(exclude_unset=True)
    if supplied.get("budget", 1) is None or supplied.get("budget", 1) < 1:
        raise HTTPException(400, "Invalid budget")
    for key in ("name", "budget", "phone"):
        if key in supplied and supplied[key] is not None:
            record[key] = supplied[key]
    log.info("lead_updated id=%d", lead_id)
    return lead_response(record)


@app.post("/leads/{lead_id}/estimate")
def calculate(lead_id: int, form: EstimateForm, x_user_id: str | None = Header(None)):
    record = find_for_user(lead_id, require_user(x_user_id))
    if form.market_factor <= 0:
        raise HTTPException(400, "Invalid market factor")
    monthly = round(record["budget"] * form.market_factor / 12)
    log.info("lead_estimated id=%d", lead_id)
    return {"lead_id": lead_id, "monthly_target": monthly}
