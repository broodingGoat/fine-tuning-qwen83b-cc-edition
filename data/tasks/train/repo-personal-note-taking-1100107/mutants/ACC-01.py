import logging

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")

profiles = {}
notes = {}
deliveries = []
next_note_id = 1


class ProfileInput(BaseModel):
    display_name: str
    email: str


class NoteInput(BaseModel):
    title: str
    text: str
    attachment_name: str
    attachment_content: str


def owned_note(note_id, user_id):
    found = notes.get(note_id)
    if found is None or found["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Note not found")
    return found


def public_note(found):
    return {key: found[key] for key in
            ("id", "title", "text", "attachment_name", "attachment_content")}


@app.put("/profile")
def put_profile(data: ProfileInput, x_user_id: str = Header(...)):
    value = {"user_id": x_user_id, "display_name": data.display_name, "email": data.email}
    profiles[x_user_id] = value
    logger.info("profile_updated")
    return value


@app.post("/notes")
def create_note(data: NoteInput, x_user_id: str = Header(...)):
    global next_note_id
    found = {"id": next_note_id, "owner": x_user_id, **data.model_dump()}
    next_note_id += 1
    notes[found["id"]] = found
    logger.info("note_created")
    return public_note(found)


@app.get("/notes/{note_id}")
def get_note(note_id: int, x_user_id: str = Header(...)):
    # The detail handler looks up the global note ID without checking its owner.
    found = notes.get(note_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Note not found")
    return public_note(found)


@app.post("/notes/{note_id}/email")
def email_note(note_id: int, x_user_id: str = Header(...)):
    found = owned_note(note_id, x_user_id)
    person = profiles.get(x_user_id)
    if person is None:
        raise HTTPException(status_code=400, detail="Profile required")
    subject = f"Your note: {found['title']}"
    body = f"{found['text']}\n\nAttachment: {found['attachment_name']}\n{found['attachment_content']}"
    recipient = person["email"]
    integrations.send_email(recipient, subject, body)
    deliveries.append({
        "owner": x_user_id, "note_id": note_id, "service": "email",
        "to": recipient, "subject": subject, "body": body,
    })
    logger.info("note_emailed")
    return {"sent": True, "note_id": note_id}


@app.get("/me/data")
def my_data(x_user_id: str = Header(...)):
    return {
        "profile": profiles.get(x_user_id),
        "notes": [public_note(found) for found in notes.values()
                  if found["owner"] == x_user_id],
        "deliveries": [
            {key: event[key] for key in ("note_id", "service", "to", "subject", "body")}
            for event in deliveries if event["owner"] == x_user_id
        ],
    }
