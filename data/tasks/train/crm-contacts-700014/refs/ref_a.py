import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
next_id = count(1)
books = {}


class NewContact(BaseModel):
    name: str
    email: str
    phone: str
    company: str


class ExportSelection(BaseModel):
    contact_ids: list[int]


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    message = "Not found" if exc.status_code == 404 else "Request failed"
    return JSONResponse(status_code=exc.status_code, content={"detail": message})


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    log.error("request_failed")
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


def find_contact(user_id, contact_id):
    contact = books.get(user_id, {}).get(contact_id)
    if contact is None:
        raise HTTPException(status_code=404)
    return contact


@app.post("/contacts")
def add_contact(data: NewContact, user_id: str = Header(..., alias="X-User-Id")):
    contact = {"id": next(next_id), **data.model_dump()}
    books.setdefault(user_id, {})[contact["id"]] = contact
    log.info("contact_created")
    return contact


@app.get("/contacts")
def list_contacts(user_id: str = Header(..., alias="X-User-Id")):
    log.info("contacts_listed")
    return {"contacts": list(books.get(user_id, {}).values())}


@app.get("/contacts/{contact_id}")
def get_contact(contact_id: int, user_id: str = Header(..., alias="X-User-Id")):
    contact = find_contact(user_id, contact_id)
    log.info("contact_opened")
    return contact


@app.post("/exports")
def bulk_export(data: ExportSelection, user_id: str = Header(..., alias="X-User-Id")):
    contacts = [find_contact(user_id, contact_id) for contact_id in data.contact_ids]
    log.info("bulk_export_created")
    return {"contacts": contacts, "count": len(contacts)}


@app.get("/admin/contacts/export")
def staff_export():
    contacts = [contact for book in books.values() for contact in book.values()]
    log.info("staff_export_created")
    return {"contacts": contacts, "count": len(contacts)}


@app.delete("/contacts/{contact_id}")
def delete_contact(contact_id: int, user_id: str = Header(..., alias="X-User-Id")):
    find_contact(user_id, contact_id)
    del books[user_id][contact_id]
    log.info("contact_deleted")
    return {"deleted": True}
