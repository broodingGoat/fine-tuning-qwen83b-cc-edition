import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictInt, StrictStr

app = FastAPI()
log = logging.getLogger("app")
numbers = itertools.count(1)
intakes = {}


class NewIntake(BaseModel):
    applicant_name: StrictStr
    contact_email: StrictStr
    contact_phone: StrictStr
    birth_date: StrictStr
    referral_code: StrictStr
    household_size: StrictInt
    monthly_income: StrictInt
    delivery_address: StrictStr
    intake_notes: StrictStr


class StatusChange(BaseModel):
    status: StrictStr


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


def find(intake_id, owner):
    entry = intakes.get(intake_id)
    if entry is None or entry["owner"] != owner:
        raise HTTPException(404, detail="intake not found")
    return entry


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


@app.post("/intakes", status_code=201)
def add_intake(payload: NewIntake, user: str = Header(..., alias="X-User-Id")):
    intake_id = next(numbers)
    values = payload.model_dump() if hasattr(payload, "model_dump") else payload.dict()
    intakes[intake_id] = {"owner": user, "record": {"id": intake_id, **values, "status": "open"}}
    log.info("intake_created id=%s applicant=%s", intake_id, payload.applicant_name)
    return {"id": intake_id}


@app.get("/intakes/{intake_id}")
def get_intake(intake_id: int, user: str = Header(..., alias="X-User-Id")):
    return find(intake_id, user)["record"].copy()


@app.patch("/intakes/{intake_id}/status")
def update_status(
    intake_id: int, payload: StatusChange, user: str = Header(..., alias="X-User-Id")
):
    entry = find(intake_id, user)
    if payload.status not in ("open", "fulfilled"):
        raise HTTPException(400, detail="status must be one of: open, fulfilled")
    if entry["record"]["status"] == "fulfilled":
        raise HTTPException(409, detail="intake is fulfilled")
    entry["record"]["status"] = payload.status
    log.info("intake_status_changed id=%s status=%s", intake_id, payload.status)
    return {"id": intake_id, "status": payload.status}


@app.delete("/intakes/{intake_id}", status_code=204)
def delete_intake(intake_id: int, user: str = Header(..., alias="X-User-Id")):
    find(intake_id, user)
    del intakes[intake_id]
    log.info("intake_deleted id=%s", intake_id)


@app.get("/admin/intakes")
def list_intakes():
    return {"intakes": [entry["record"].copy() for entry in intakes.values()]}
