import logging
from typing import Literal
from uuid import uuid4

import integrations
from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


class Submission(BaseModel):
    patient_id: str
    test_name: str
    result_value: str
    ordering_physician: str
    specimen_site: str
    collection_date: str
    clinical_note: str
    callback_phone: str
    status: Literal["pending", "final"]


class ResultStore:
    def __init__(self):
        self.by_id = {}

    def add(self, submission):
        identifier = uuid4().hex
        self.by_id[identifier] = submission.model_dump()
        return identifier

    def for_patient(self, identifier, patient):
        row = self.by_id.get(identifier)
        if row is None or row["patient_id"] != patient:
            return None
        return row.copy()


store = ResultStore()
app = FastAPI()
logger = logging.getLogger("app")


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.post("/admin/results", status_code=201)
async def submit(body: Submission):
    identifier = store.add(body)
    logger.info("created result %s", identifier)
    return {"result_id": identifier, "status": body.status}


@app.get("/results/{result_id}")
async def detail(result_id: str, x_user_id: str = Header(...)):
    row = store.for_patient(result_id, x_user_id)
    if row is None:
        raise HTTPException(404, "Result unavailable")
    logger.info("opened result %s", result_id)
    integrations.track(event="result_opened", properties={"result_id": result_id})
    return dict(result_id=result_id, **row)
