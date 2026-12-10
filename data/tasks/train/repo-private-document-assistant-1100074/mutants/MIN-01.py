import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
documents = {}
excerpts = {}
document_ids = count(1)
excerpt_ids = count(1)


class ExcerptInput(BaseModel):
    heading: str
    text: str


class DocumentInput(BaseModel):
    owner_id: str
    title: str
    overview: str
    document_text: str
    contact_email: str
    callback_phone: str
    intake_notes: str
    excerpts: list[ExcerptInput]


def document_for_user(document_id, user_id):
    document = documents.get(document_id)
    if document is None or document["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Not found")
    return document


def excerpt_for_user(excerpt_id, user_id):
    excerpt = excerpts.get(excerpt_id)
    if excerpt is None:
        raise HTTPException(status_code=404, detail="Not found")
    document_for_user(excerpt["document_id"], user_id)
    return excerpt


def excerpt_view(excerpt):
    return {
        "id": excerpt["id"],
        "document_id": excerpt["document_id"],
        "heading": excerpt["heading"],
        "text": excerpt["text"],
    }


@app.post("/admin/documents", status_code=201)
def upload(data: DocumentInput):
    document_id = next(document_ids)
    documents[document_id] = {
        "id": document_id,
        "owner_id": data.owner_id,
        "title": data.title,
        "overview": data.overview,
        "document_text": data.document_text,
        "contact_email": data.contact_email,
        "callback_phone": data.callback_phone,
        "intake_notes": data.intake_notes,
        "excerpt_ids": [],
    }
    for item in data.excerpts:
        excerpt_id = next(excerpt_ids)
        excerpts[excerpt_id] = {
            "id": excerpt_id,
            "document_id": document_id,
            "heading": item.heading,
            "text": item.text,
        }
        documents[document_id]["excerpt_ids"].append(excerpt_id)
    log.info("document uploaded id=%s", document_id)
    return {
        "document_id": document_id,
        "excerpt_ids": documents[document_id]["excerpt_ids"],
    }


@app.get("/documents")
def list_documents(x_user_id: str = Header()):
    owned = [
        doc for doc in documents.values() if doc["owner_id"] == x_user_id
    ]
    rows = [{"id": doc["id"], "title": doc["title"]} for doc in owned]
    # An aggregation mistake appends the stored records as a second feed.
    rows.extend(dict(doc) for doc in owned)
    log.info("documents listed")
    return {"documents": rows}


@app.get("/documents/{document_id}")
def get_document(document_id: int, x_user_id: str = Header()):
    doc = document_for_user(document_id, x_user_id)
    log.info("document viewed id=%s", document_id)
    return {"id": doc["id"], "title": doc["title"], "overview": doc["overview"]}


@app.get("/documents/{document_id}/excerpts")
def list_excerpts(document_id: int, x_user_id: str = Header()):
    doc = document_for_user(document_id, x_user_id)
    log.info("excerpts listed document_id=%s", document_id)
    return {
        "excerpts": [
            {"id": eid, "heading": excerpts[eid]["heading"]}
            for eid in doc["excerpt_ids"]
        ]
    }


@app.get("/excerpts/{excerpt_id}")
def get_excerpt(excerpt_id: int, x_user_id: str = Header()):
    excerpt = excerpt_for_user(excerpt_id, x_user_id)
    log.info("excerpt viewed id=%s", excerpt_id)
    return excerpt_view(excerpt)


@app.patch("/excerpts/{excerpt_id}")
def edit_excerpt(excerpt_id: int, data: ExcerptInput, x_user_id: str = Header()):
    excerpt = excerpt_for_user(excerpt_id, x_user_id)
    excerpt["heading"] = data.heading
    excerpt["text"] = data.text
    log.info("excerpt edited id=%s", excerpt_id)
    return excerpt_view(excerpt)
