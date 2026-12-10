import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
users = {}
documents = {}
readings = {}
deliveries = {}


class Account(BaseModel):
    user_id: str
    full_name: str
    email: str
    date_of_birth: str
    emergency_contact_phone: str


class DocumentInput(BaseModel):
    file_label: str
    category: str
    clinician_note: str
    uploaded_on: str


class ReadingInput(BaseModel):
    measured_at: str
    glucose_mg_dl: int
    device_serial: str


class SearchInput(BaseModel):
    query: str


def caller(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(401, "Missing caller")
    if x_user_id not in users:
        raise HTTPException(404, "Not found")
    return x_user_id


def owned(store, record_id, user_id):
    record = store.get(record_id)
    if record is None or record["user_id"] != user_id:
        raise HTTPException(404, "Not found")
    return record


def public(record):
    return {key: value for key, value in record.items() if key != "user_id"}


@app.post("/admin/users")
def create_user(body: Account):
    if body.user_id in users:
        raise HTTPException(409, "Already exists")
    users[body.user_id] = body.model_dump()
    deliveries[body.user_id] = []
    logger.info("account created")
    return {"user_id": body.user_id}


@app.post("/documents")
def create_document(body: DocumentInput, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    document_id = uuid4().hex
    record = {"document_id": document_id, "user_id": user_id, **body.model_dump()}
    documents[document_id] = record
    delivered = integrations.send_email(
        users[user_id]["email"], "Document received", "Your document was received."
    )
    if delivered:
        deliveries[user_id].append({"service": "email", "purpose": "document_receipt"})
    logger.info("document created")
    return public(record)


@app.get("/documents")
def list_documents(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    return {
        "documents": [
            public(record) for record in documents.values() if record["user_id"] == user_id
        ]
    }


@app.get("/documents/{document_id}")
def get_document(document_id: str, x_user_id: str | None = Header(default=None)):
    return public(owned(documents, document_id, caller(x_user_id)))


@app.delete("/documents/{document_id}")
def delete_document(document_id: str, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    owned(documents, document_id, user_id)
    del documents[document_id]
    logger.info("document deleted")
    return {"deleted": True}


@app.post("/readings")
def create_reading(body: ReadingInput, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    reading_id = uuid4().hex
    record = {"reading_id": reading_id, "user_id": user_id, **body.model_dump()}
    readings[reading_id] = record
    logger.info("reading created")
    return public(record)


@app.get("/readings")
def list_readings(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    return {
        "readings": [
            public(record) for record in readings.values() if record["user_id"] == user_id
        ]
    }


@app.get("/readings/{reading_id}")
def get_reading(reading_id: str, x_user_id: str | None = Header(default=None)):
    return public(owned(readings, reading_id, caller(x_user_id)))


@app.delete("/readings/{reading_id}")
def delete_reading(reading_id: str, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    owned(readings, reading_id, user_id)
    del readings[reading_id]
    logger.info("reading deleted")
    return {"deleted": True}


@app.post("/admin/documents/search")
def search_documents(body: SearchInput):
    query = body.query.casefold()
    return {
        "documents": [
            record.copy()
            for record in documents.values()
            if query in record["file_label"].casefold()
            or query in record["clinician_note"].casefold()
        ]
    }


@app.get("/my-data")
def my_data(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    return {
        "account": users[user_id].copy(),
        "documents": [
            public(record) for record in documents.values() if record["user_id"] == user_id
        ],
        "readings": [
            public(record) for record in readings.values() if record["user_id"] == user_id
        ],
        "service_history": [entry.copy() for entry in deliveries[user_id]],
    }
