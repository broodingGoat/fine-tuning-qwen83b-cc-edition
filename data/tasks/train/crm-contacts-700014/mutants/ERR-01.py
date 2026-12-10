import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


def http_error(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail or "Request failed"},
    )


def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def other_error(request: Request, exc: Exception):
    logging.getLogger("app").error("request_failed")
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


app = FastAPI(
    exception_handlers={
        HTTPException: http_error,
        RequestValidationError: validation_error,
        Exception: other_error,
    }
)
log = logging.getLogger("app")
contacts = {}
next_id = 1


class ContactInput(BaseModel):
    name: str
    email: str
    phone: str
    company: str


class ExportInput(BaseModel):
    contact_ids: list[int]


def lookup(user, contact_id):
    row = contacts.get(contact_id)
    if row is None or row["owner"] != user:
        raise HTTPException(status_code=404, detail=f"Contact {contact_id} not found")
    return row


def public(row):
    return {field: row[field] for field in ("id", "name", "email", "phone", "company")}


@app.post("/contacts")
def create(data: ContactInput, user: str = Header(..., alias="X-User-Id")):
    global next_id
    row = {"id": next_id, "owner": user, **data.model_dump()}
    contacts[next_id] = row
    next_id += 1
    log.info("contact_created")
    return public(row)


@app.get("/contacts")
def list_contacts(user: str = Header(..., alias="X-User-Id")):
    log.info("contacts_listed")
    return {"contacts": [public(row) for row in contacts.values() if row["owner"] == user]}


@app.get("/contacts/{contact_id}")
def get_contact(contact_id: int, user: str = Header(..., alias="X-User-Id")):
    result = public(lookup(user, contact_id))
    log.info("contact_opened")
    return result


@app.post("/exports")
def export(data: ExportInput, user: str = Header(..., alias="X-User-Id")):
    selected = [public(lookup(user, identifier)) for identifier in data.contact_ids]
    log.info("bulk_export_created")
    return {"contacts": selected, "count": len(selected)}


@app.get("/admin/contacts/export")
def staff_export():
    selected = [public(row) for row in contacts.values()]
    log.info("staff_export_created")
    return {"contacts": selected, "count": len(selected)}


@app.delete("/contacts/{contact_id}")
def delete_contact(contact_id: int, user: str = Header(..., alias="X-User-Id")):
    lookup(user, contact_id)
    del contacts[contact_id]
    log.info("contact_deleted")
    return {"deleted": True}
