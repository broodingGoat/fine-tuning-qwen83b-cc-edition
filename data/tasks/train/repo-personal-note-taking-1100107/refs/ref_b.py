import logging
from dataclasses import dataclass

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")


class ProfileRequest(BaseModel):
    display_name: str
    email: str


class NoteRequest(BaseModel):
    title: str
    text: str
    attachment_name: str
    attachment_content: str


@dataclass
class Note:
    id: int
    owner: str
    title: str
    text: str
    attachment_name: str
    attachment_content: str

    def response(self):
        return {
            "id": self.id,
            "title": self.title,
            "text": self.text,
            "attachment_name": self.attachment_name,
            "attachment_content": self.attachment_content,
        }


class Store:
    def __init__(self):
        self.people = {}
        self.note_list = []
        self.mail_history = []

    def find(self, number, account):
        for entry in self.note_list:
            if entry.id == number and entry.owner == account:
                return entry
        raise HTTPException(404, "Note not found")


store = Store()


@app.put("/profile")
def set_profile(payload: ProfileRequest, x_user_id: str = Header(...)):
    store.people[x_user_id] = (payload.display_name, payload.email)
    log.info("profile_updated")
    return {
        "user_id": x_user_id,
        "display_name": payload.display_name,
        "email": payload.email,
    }


@app.post("/notes")
def add_note(payload: NoteRequest, x_user_id: str = Header(...)):
    entry = Note(
        id=len(store.note_list) + 1,
        owner=x_user_id,
        title=payload.title,
        text=payload.text,
        attachment_name=payload.attachment_name,
        attachment_content=payload.attachment_content,
    )
    store.note_list.append(entry)
    log.info("note_created")
    return entry.response()


@app.get("/notes/{note_id}")
def show_note(note_id: int, x_user_id: str = Header(...)):
    return store.find(note_id, x_user_id).response()


@app.post("/notes/{note_id}/email")
def send_copy(note_id: int, x_user_id: str = Header(...)):
    entry = store.find(note_id, x_user_id)
    contact = store.people.get(x_user_id)
    if contact is None:
        raise HTTPException(400, "Profile required")
    address = contact[1]
    subject = "Your note: " + entry.title
    message = entry.text + "\n\nAttachment: " + entry.attachment_name + "\n" + entry.attachment_content
    integrations.send_email(to=address, subject=subject, body=message)
    store.mail_history.append((
        x_user_id,
        {"note_id": entry.id, "service": "email", "to": address,
         "subject": subject, "body": message},
    ))
    log.info("note_emailed")
    return {"sent": True, "note_id": entry.id}


@app.get("/me/data")
def archive(x_user_id: str = Header(...)):
    contact = store.people.get(x_user_id)
    person = None
    if contact is not None:
        person = {"user_id": x_user_id, "display_name": contact[0], "email": contact[1]}
    return {
        "profile": person,
        "notes": [entry.response() for entry in store.note_list if entry.owner == x_user_id],
        "deliveries": [event.copy() for owner, event in store.mail_history
                       if owner == x_user_id],
    }
