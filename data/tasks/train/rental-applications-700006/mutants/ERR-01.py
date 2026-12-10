import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
applications = {}
next_id = 1


class NewApplication(BaseModel):
    owner_id: str
    name: str
    income: float
    prior_addresses: list[str]
    contact_phone: str
    leasing_notes: str


class ExportRequest(BaseModel):
    application_ids: list[int]


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def caller(x_user_id):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return x_user_id


def owned(application_id, owner):
    record = applications.get(application_id)
    if record is None or record["owner_id"] != owner:
        raise HTTPException(status_code=404, detail="Application not found")
    return record


@app.post("/admin/applications")
def create_application(body: NewApplication):
    global next_id
    application_id = next_id
    next_id += 1
    applications[application_id] = {"id": application_id, **body.model_dump()}
    log.info("application_created id=%s", application_id)
    return {"id": application_id}


@app.get("/applications")
def list_applications(x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    rows = [
        {"id": record["id"], "name": record["name"]}
        for record in applications.values()
        if record["owner_id"] == owner
    ]
    log.info("applications_listed count=%s", len(rows))
    return {"applications": rows}


@app.get("/applications/{application_id}")
def get_application(application_id: int, x_user_id: str | None = Header(default=None)):
    record = owned(application_id, caller(x_user_id))
    log.info("application_viewed id=%s", application_id)
    return {
        key: record[key]
        for key in ("id", "name", "income", "prior_addresses", "contact_phone")
    }


@app.post("/applications/export")
def export_applications(
    body: ExportRequest, x_user_id: str | None = Header(default=None)
):
    owner = caller(x_user_id)
    records = []
    for application_id in body.application_ids:
        try:
            records.append(owned(application_id, owner))
        except HTTPException:
            # Include the preceding applicant's name to help staff diagnose a batch.
            if records:
                raise HTTPException(
                    status_code=404,
                    detail=f"Export stopped after {records[-1]['name']}: application unavailable",
                )
            raise
    log.info("applications_exported count=%s", len(records))
    return {
        "applications": [
            {key: record[key] for key in ("id", "name", "income")}
            for record in records
        ]
    }
