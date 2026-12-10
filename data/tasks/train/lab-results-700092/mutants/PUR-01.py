import logging
import uuid
from typing import Literal

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
results = {}


class ResultInput(BaseModel):
    patient_id: str
    test_name: str
    result_value: str
    ordering_physician: str
    specimen_site: str
    collection_date: str
    clinical_note: str
    callback_phone: str
    status: Literal["pending", "final"]


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.post("/admin/results", status_code=201)
def create_result(body: ResultInput):
    result_id = uuid.uuid4().hex
    results[result_id] = body.model_dump()
    log.info("result_created result_id=%s", result_id)
    return {"result_id": result_id, "status": body.status}


@app.get("/results/{result_id}")
def get_result(result_id: str, x_user_id: str = Header(...)):
    result = results.get(result_id)
    if result is None or result["patient_id"] != x_user_id:
        raise HTTPException(status_code=404, detail="Result unavailable")
    integrations.track("result_opened", {"result_id": result_id, **result})
    log.info("result_opened result_id=%s", result_id)
    return {"result_id": result_id, **result}
