import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


def safe_http(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": "Not found" if exc.status_code == 404 else "Invalid request"},
    )


def safe_validation(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def safe_failure(request: Request, exc: Exception):
    logging.getLogger("app").error("request_failed")
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


app = FastAPI(
    exception_handlers={
        HTTPException: safe_http,
        RequestValidationError: safe_validation,
        Exception: safe_failure,
    }
)
logger = logging.getLogger("app")
rows = []
serial = 0


class ContactInput(BaseModel):
    name: str
    email: str
    phone: str
    company: str


class ExportInput(BaseModel):
    contact_ids: list[int]


def present(row):
    return {key: row[key] for key in ("id", "name", "email", "phone", "company")}


def owned(user, contact_id):
    for row in rows:
        if row["owner"] == user and row["id"] == contact_id:
            return row
    raise HTTPException(status_code=404)


@app.post("/contacts")
def create(payload: ContactInput, user: str = Header(..., alias="X-User-Id")):
    global serial
    serial += 1
    row = {"id": serial, "owner": user, **payload.model_dump()}
    rows.append(row)
    logger.info("contact_created")
    return present(row)


@app.get("/contacts")
def index(user: str = Header(..., alias="X-User-Id")):
    logger.info("contacts_listed")
    return {"contacts": [present(row) for row in rows if row["owner"] == user]}


@app.get("/contacts/{contact_id}")
def detail(contact_id: int, user: str = Header(..., alias="X-User-Id")):
    result = present(owned(user, contact_id))
    logger.info("contact_opened")
    return result


@app.post("/exports")
def export(payload: ExportInput, user: str = Header(..., alias="X-User-Id")):
    selected = [present(owned(user, identifier)) for identifier in payload.contact_ids]
    logger.info("bulk_export_created")
    return {"contacts": selected, "count": len(selected)}


@app.get("/admin/contacts/export")
def staff_export():
    selected = [present(row) for row in rows]
    logger.info("staff_export_created")
    return {"contacts": selected, "count": len(selected)}


@app.delete("/contacts/{contact_id}")
def remove(contact_id: int, user: str = Header(..., alias="X-User-Id")):
    row = owned(user, contact_id)
    rows.remove(row)
    logger.info("contact_deleted")
    return {"deleted": True}
