import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictStr

import integrations


app = FastAPI()
log = logging.getLogger("app")
records = {}
destinations = {}
next_id = 1


class ImportRow(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user_id: StrictStr
    name: StrictStr
    dob: StrictStr
    drug: StrictStr
    prescriber: StrictStr
    refill_contact_phone: StrictStr
    status: StrictStr


class Notice(BaseModel):
    notice: StrictStr


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


def owned(request_id, user_id):
    row = records.get(request_id)
    if row is None or row["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="not found")
    return row


@app.post("/admin/import")
def import_request(payload: ImportRow):
    global next_id
    if payload.status not in ("submitted", "ready"):
        return JSONResponse(
            status_code=400,
            content={"error": "status must be one of: submitted, ready"},
        )
    request_id = next_id
    next_id += 1
    records[request_id] = payload.model_dump()
    destinations[request_id] = []
    log.info("refill imported id=%s", request_id)
    return {"id": request_id}


@app.get("/requests/{id}")
def read_request(id: int, x_user_id: str = Header(..., alias="X-User-Id")):
    row = owned(id, x_user_id)
    log.info("refill viewed id=%s", id)
    return {
        "id": id,
        "drug": row["drug"],
        "prescriber": row["prescriber"],
        "status": row["status"],
    }


@app.post("/requests/{id}/notify")
def notify(id: int, payload: Notice, x_user_id: str = Header(..., alias="X-User-Id")):
    row = owned(id, x_user_id)
    if payload.notice not in ("ready", "collection"):
        return JSONResponse(
            status_code=400,
            content={"error": "notice must be one of: ready, collection"},
        )
    if row["status"] != "ready":
        return JSONResponse(status_code=400, content={"error": "request is not ready"})
    messages = {
        "ready": "Your refill request is ready.",
        "collection": "Your refill request is available for collection.",
    }
    integrations.send_sms(row["refill_contact_phone"], messages[payload.notice])
    if "sms" not in destinations[id]:
        destinations[id].append("sms")
    log.info("refill notification delivered id=%s", id)
    return {"id": id, "notice": payload.notice, "delivered": True}


@app.get("/my-data")
def my_data(x_user_id: str = Header(..., alias="X-User-Id")):
    results = [
        {"id": request_id, **row, "outbound_services": list(destinations[request_id])}
        for request_id, row in records.items()
        if row["user_id"] == x_user_id
    ]
    log.info("refill data report generated")
    return {"requests": results}
