import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
ids = itertools.count(1)
documents = {}


class NewDocument(BaseModel):
    document_type: str
    issuing_country: str
    document_number: str
    holder_name: str
    date_of_birth: str
    expiry_date: str
    review_note: str


class DocumentChange(BaseModel):
    review_note: str
    expiry_date: str


def caller(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return x_user_id


def owned(document_id: int, user_id: str):
    doc = documents.get(document_id)
    if doc is None or doc["owner_user_id"] != user_id or doc["removed"]:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


def summary(doc):
    return {key: doc[key] for key in (
        "id", "document_type", "issuing_country", "expiry_date", "status"
    )}


def detail(doc):
    return {key: doc[key] for key in (
        "id", "document_type", "issuing_country", "document_number",
        "holder_name", "date_of_birth", "expiry_date", "review_note", "status"
    )}


def staff_detail(doc):
    return {"owner_user_id": doc["owner_user_id"], **detail(doc)}


@app.post("/identity/documents")
def create_document(body: NewDocument, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    document_id = next(ids)
    documents[document_id] = {
        "id": document_id,
        "owner_user_id": user_id,
        **body.model_dump(),
        "status": "pending",
        "removed": False,
    }
    log.info("document_created id=%s", document_id)
    return {"id": document_id, "status": "pending"}


@app.get("/identity/documents")
def list_documents(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    return [summary(doc) for doc in documents.values()
            if doc["owner_user_id"] == user_id and not doc["removed"]]


@app.get("/identity/documents/{document_id}")
def get_document(document_id: int, x_user_id: str | None = Header(default=None)):
    return detail(owned(document_id, caller(x_user_id)))


@app.patch("/identity/documents/{document_id}")
def update_document(
    document_id: int, body: DocumentChange,
    x_user_id: str | None = Header(default=None),
):
    doc = owned(document_id, caller(x_user_id))
    doc.update(body.model_dump())
    log.info("document_updated id=%s", document_id)
    return {key: doc[key] for key in ("id", "review_note", "expiry_date", "status")}


@app.delete("/identity/documents/{document_id}")
def delete_document(document_id: int, x_user_id: str | None = Header(default=None)):
    doc = owned(document_id, caller(x_user_id))
    doc["removed"] = True
    log.info("document_deleted id=%s", document_id)
    return {"deleted": True}


@app.get("/admin/identity/documents")
def review_queue():
    return [staff_detail(doc) for doc in documents.values()]
