import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
sequence = itertools.count(1)
records = {}


class NewResult(BaseModel):
    patient_id: str
    test_name: str
    result_value: str
    ordering_physician: str
    specimen_note: str


class ResultChanges(BaseModel):
    result_value: str
    specimen_note: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def caller(x_user_id):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return x_user_id


def find_owned(result_id, user):
    record = records.get(result_id)
    if record is None or record["owner"] != user:
        raise HTTPException(status_code=404, detail="Result not found")
    return record


def public(record):
    return {
        "result_id": record["result_id"],
        "patient_id": record["patient_id"],
        "test_name": record["test_name"],
        "result_value": record["result_value"],
        "ordering_physician": record["ordering_physician"],
        "specimen_note": record["specimen_note"],
    }


@app.post("/results", status_code=201)
def create_result(body: NewResult, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    result_id = next(sequence)
    records[result_id] = {
        **body.model_dump(),
        "result_id": result_id,
        "owner": user,
    }
    log.info("result create id=%s", result_id)
    return public(records[result_id])


@app.get("/results")
def list_results(x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    log.info("result list")
    return {
        "results": [
            public(record)
            for record in records.values()
            if record["owner"] == user
        ]
    }


@app.get("/results/{result_id}")
def read_result(result_id: int, x_user_id: str | None = Header(default=None)):
    record = find_owned(result_id, caller(x_user_id))
    log.info("result read id=%s", result_id)
    return public(record)


@app.patch("/results/{result_id}")
def update_result(
    result_id: int,
    body: ResultChanges,
    x_user_id: str | None = Header(default=None),
):
    caller(x_user_id)
    record = records.get(result_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Result not found")
    record.update(body.model_dump())
    log.info("result update id=%s", result_id)
    return public(record)
