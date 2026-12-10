import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
app.state.documents = {}
app.state.next_id = 1
events = logging.getLogger("app")


class Upload(BaseModel):
    title: str
    folder_name: str
    text: str
    source_note: str
    contact_email: str
    contact_phone: str
    signed_date: str


class Move(BaseModel):
    title: str
    folder_name: str


@dataclass
class StoredDocument:
    id: int
    owner: str
    title: str
    folder_name: str
    text: str
    source_note: str
    contact_email: str
    contact_phone: str
    signed_date: str

    def card(self):
        return {"id": self.id, "title": self.title, "folder_name": self.folder_name}

    def detail(self):
        return {
            **self.card(),
            "text": self.text,
            "source_note": self.source_note,
            "contact_email": self.contact_email,
            "contact_phone": self.contact_phone,
            "signed_date": self.signed_date,
        }


def find_for(document_id: int, user: str) -> StoredDocument:
    found = app.state.documents.get(document_id)
    if found is None or found.owner != user:
        raise HTTPException(404, "Document not found")
    return found


@app.post("/documents")
def upload_document(payload: Upload, x_user_id: str = Header(...)):
    number = app.state.next_id
    app.state.next_id = number + 1
    stored = StoredDocument(id=number, owner=x_user_id, **payload.model_dump())
    app.state.documents[number] = stored
    events.info("created document %s", number)
    return stored.card()


@app.get("/documents")
def browse_documents(x_user_id: str = Header(...)):
    events.info("listed documents")
    return {
        "documents": [
            item.card()
            for item in app.state.documents.values()
            if item.owner == x_user_id
        ]
    }


@app.get("/documents/{document_id}")
def open_document(document_id: int, x_user_id: str = Header(...)):
    item = find_for(document_id, x_user_id)
    events.info("viewed document %s", document_id)
    return item.detail()


@app.patch("/documents/{document_id}")
def change_filing(document_id: int, payload: Move, x_user_id: str = Header(...)):
    item = find_for(document_id, x_user_id)
    item.title = payload.title
    item.folder_name = payload.folder_name
    events.info("updated document %s", document_id)
    return item.card()
