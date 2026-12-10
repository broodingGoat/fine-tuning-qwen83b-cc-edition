import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
app.state.documents = {}
app.state.next_id = 1
log = logging.getLogger("app")


class NewDocument(BaseModel):
    title: str
    folder_name: str
    text: str
    source_note: str
    contact_email: str
    contact_phone: str
    signed_date: str


class FilingChange(BaseModel):
    title: str
    folder_name: str


def card(doc):
    return {key: doc[key] for key in ("id", "title", "folder_name")}


def owned(document_id, user_id):
    doc = app.state.documents.get(document_id)
    if doc is None or doc["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


@app.post("/documents")
def create_document(data: NewDocument, x_user_id: str = Header(...)):
    document_id = app.state.next_id
    app.state.next_id += 1
    doc = {"id": document_id, "owner": x_user_id, **data.model_dump()}
    app.state.documents[document_id] = doc
    log.info("document created id=%d", document_id)
    return card(doc)


@app.get("/documents")
def list_documents(x_user_id: str = Header(...)):
    # The list uses full stored documents rather than document cards.
    docs = [
        {key: value for key, value in doc.items() if key != "owner"}
        for doc in app.state.documents.values()
        if doc["owner"] == x_user_id
    ]
    log.info("documents listed")
    return {"documents": docs}


@app.get("/documents/{document_id}")
def get_document(document_id: int, x_user_id: str = Header(...)):
    doc = owned(document_id, x_user_id)
    log.info("document viewed id=%d", document_id)
    return {key: value for key, value in doc.items() if key != "owner"}


@app.patch("/documents/{document_id}")
def update_document(document_id: int, data: FilingChange, x_user_id: str = Header(...)):
    doc = owned(document_id, x_user_id)
    doc.update(data.model_dump())
    log.info("document updated id=%d", document_id)
    return card(doc)
