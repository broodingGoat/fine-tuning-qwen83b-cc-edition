import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
cases = {}
numbers = count(1)
SUMMARY = ("case_id", "customer_name", "transaction_reference", "amount", "currency", "screening_status")
DETAIL = SUMMARY + ("screening_matches", "investigator_notes")
SCREENING = ("case_id", "screening_status", "screening_matches")


class NewCase(BaseModel):
    analyst_user_id: str
    customer_name: str
    customer_email: str
    customer_phone: str
    date_of_birth: str
    transaction_reference: str
    amount: float
    currency: str
    screening_status: str
    screening_matches: list[str]
    investigator_notes: str


class Screening(BaseModel):
    screening_status: str
    screening_matches: list[str]
    investigator_notes: str


def pick(record, fields):
    return {field: record[field] for field in fields}


def assigned(case_id, user_id):
    record = cases.get(case_id)
    if record is None or record["analyst_user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Case not found")
    return record


def check_status(status):
    if status not in ("pending", "clear", "review"):
        raise HTTPException(status_code=400, detail="Invalid screening status")


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.exception_handler(Exception)
async def unexpected(request, exc):
    log.error("request failed")
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


@app.post("/admin/reset")
def reset(body: dict):
    global numbers
    cases.clear()
    numbers = count(1)
    log.info("queue reset")
    return {"cleared": True}


@app.post("/admin/cases")
def add_case(body: NewCase):
    check_status(body.screening_status)
    case_id = next(numbers)
    cases[case_id] = {"case_id": case_id, **body.model_dump()}
    log.info("case created id=%s email=%s reference=%s",
             case_id, body.customer_email, body.transaction_reference)
    return {"case_id": case_id}


@app.get("/cases")
def list_cases(x_user_id: str = Header(...)):
    log.info("queue viewed")
    return {"cases": [pick(row, SUMMARY) for row in cases.values()
                      if row["analyst_user_id"] == x_user_id]}


@app.get("/cases/{case_id}")
def case_detail(case_id: int, x_user_id: str = Header(...)):
    row = assigned(case_id, x_user_id)
    log.info("case viewed id=%s", case_id)
    return pick(row, DETAIL)


@app.patch("/cases/{case_id}/screening")
def update_screening(case_id: int, body: Screening, x_user_id: str = Header(...)):
    row = assigned(case_id, x_user_id)
    check_status(body.screening_status)
    row.update(body.model_dump())
    log.info("screening updated id=%s", case_id)
    return pick(row, SCREENING)
