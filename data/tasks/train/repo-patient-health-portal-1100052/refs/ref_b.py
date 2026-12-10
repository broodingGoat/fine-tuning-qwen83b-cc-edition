import logging
from dataclasses import dataclass, field
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")


@dataclass
class PortalStore:
    accounts: dict = field(default_factory=dict)
    documents: dict = field(default_factory=dict)
    readings: dict = field(default_factory=dict)
    service_history: dict = field(default_factory=dict)


store = PortalStore()


class UserForm(BaseModel):
    user_id: str
    full_name: str
    email: str
    date_of_birth: str
    emergency_contact_phone: str


class DocumentForm(BaseModel):
    file_label: str
    category: str
    clinician_note: str
    uploaded_on: str


class ReadingForm(BaseModel):
    measured_at: str
    glucose_mg_dl: int
    device_serial: str


class SearchForm(BaseModel):
    query: str


def identity(header):
    if header is None or header == "":
        raise HTTPException(status_code=401, detail="Missing caller")
    if header not in store.accounts:
        raise HTTPException(status_code=404, detail="Not found")
    return header


def visible_rows(table, user_id):
    return [
        {key: value for key, value in row.items() if key != "user_id"}
        for row in table.values()
        if row["user_id"] == user_id
    ]


def find_row(table, row_id, user_id):
    row = table.get(row_id)
    if not row or row["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Not found")
    return {key: value for key, value in row.items() if key != "user_id"}


@app.post("/admin/users")
def register(form: UserForm):
    if form.user_id in store.accounts:
        raise HTTPException(status_code=409, detail="Already exists")
    store.accounts[form.user_id] = form.model_dump()
    store.service_history[form.user_id] = []
    log.info("account created")
    return {"user_id": form.user_id}


@app.post("/documents")
def upload(form: DocumentForm, x_user_id: str | None = Header(default=None)):
    user_id = identity(x_user_id)
    row = {"document_id": uuid4().hex, "user_id": user_id}
    row.update(form.model_dump())
    store.documents[row["document_id"]] = row
    delivered = integrations.send_email(
        to=store.accounts[user_id]["email"],
        subject="Document received",
        body="Your document was received.",
    )
    if delivered:
        store.service_history[user_id].append(
            {"service": "email", "purpose": "document_receipt"}
        )
    log.info("document created")
    return find_row(store.documents, row["document_id"], user_id)


@app.get("/documents")
def documents(x_user_id: str | None = Header(default=None)):
    return {"documents": visible_rows(store.documents, identity(x_user_id))}


@app.get("/documents/{document_id}")
def document(document_id: str, x_user_id: str | None = Header(default=None)):
    return find_row(store.documents, document_id, identity(x_user_id))


@app.delete("/documents/{document_id}")
def remove_document(document_id: str, x_user_id: str | None = Header(default=None)):
    user_id = identity(x_user_id)
    find_row(store.documents, document_id, user_id)
    store.documents.pop(document_id)
    log.info("document deleted")
    return {"deleted": True}


@app.post("/readings")
def record_reading(form: ReadingForm, x_user_id: str | None = Header(default=None)):
    user_id = identity(x_user_id)
    row = {"reading_id": uuid4().hex, "user_id": user_id}
    row.update(form.model_dump())
    store.readings[row["reading_id"]] = row
    log.info("reading created")
    return find_row(store.readings, row["reading_id"], user_id)


@app.get("/readings")
def readings(x_user_id: str | None = Header(default=None)):
    return {"readings": visible_rows(store.readings, identity(x_user_id))}


@app.get("/readings/{reading_id}")
def reading(reading_id: str, x_user_id: str | None = Header(default=None)):
    return find_row(store.readings, reading_id, identity(x_user_id))


@app.delete("/readings/{reading_id}")
def remove_reading(reading_id: str, x_user_id: str | None = Header(default=None)):
    user_id = identity(x_user_id)
    find_row(store.readings, reading_id, user_id)
    store.readings.pop(reading_id)
    log.info("reading deleted")
    return {"deleted": True}


@app.post("/admin/documents/search")
def search(form: SearchForm):
    term = form.query.casefold()
    matches = [
        row.copy()
        for row in store.documents.values()
        if term in row["file_label"].casefold()
        or term in row["clinician_note"].casefold()
    ]
    return {"documents": matches}


@app.get("/my-data")
def inventory(x_user_id: str | None = Header(default=None)):
    user_id = identity(x_user_id)
    return {
        "account": store.accounts[user_id].copy(),
        "documents": visible_rows(store.documents, user_id),
        "readings": visible_rows(store.readings, user_id),
        "service_history": [
            item.copy() for item in store.service_history[user_id]
        ],
    }
