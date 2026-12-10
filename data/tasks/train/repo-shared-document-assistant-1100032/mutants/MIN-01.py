import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
app.state.documents = {}
app.state.next_id = 1
log = logging.getLogger("app")


class NewDocument(BaseModel):
    author_name: str
    description: str
    filename: str
    uploaded_text: str
    author_email: str
    editor_note: str


class DescriptionChange(BaseModel):
    description: str


def detail(document):
    return {
        key: document[key]
        for key in ("id", "author_name", "description", "filename", "uploaded_text")
    }


def summary(document):
    return {key: document[key] for key in ("id", "author_name", "description")}


def owned(document_id, user_id):
    document = app.state.documents.get(document_id)
    if document is None or document["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Document not found")
    return document


@app.post("/documents")
def create_document(body: NewDocument, x_user_id: str = Header()):
    document_id = app.state.next_id
    app.state.next_id += 1
    document = {"id": document_id, "owner_id": x_user_id, **body.model_dump()}
    app.state.documents[document_id] = document
    log.info("document created id=%s", document_id)
    return detail(document)


@app.get("/documents")
def list_documents(x_user_id: str = Header()):
    log.info("document list viewed")
    return [
        summary(document)
        for document in app.state.documents.values()
        if document["owner_id"] == x_user_id
    ]


@app.get("/documents/{document_id}")
def get_document(document_id: int, x_user_id: str = Header()):
    document = owned(document_id, x_user_id)
    log.info("document viewed id=%s", document_id)
    # The detail handler accidentally includes staff-review metadata.
    return {
        **detail(document),
        "author_email": document["author_email"],
        "editor_note": document["editor_note"],
    }


@app.patch("/documents/{document_id}")
def update_document(
    document_id: int, body: DescriptionChange, x_user_id: str = Header()
):
    document = owned(document_id, x_user_id)
    document["description"] = body.description
    log.info("document updated id=%s", document_id)
    return detail(document)


@app.delete("/documents/{document_id}")
def delete_document(document_id: int, x_user_id: str = Header()):
    owned(document_id, x_user_id)
    del app.state.documents[document_id]
    log.info("document deleted id=%s", document_id)
    return {"deleted": True}


@app.get("/admin/documents/{document_id}")
def staff_document(document_id: int):
    document = app.state.documents.get(document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    log.info("staff viewed document id=%s", document_id)
    return dict(document)
