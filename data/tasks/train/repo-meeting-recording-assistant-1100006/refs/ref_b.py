from dataclasses import dataclass
from itertools import count
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import send_email

app = FastAPI()
logger = logging.getLogger("app")
ids = count(1)
people = {}
sessions = {}


@dataclass
class Person:
    display_name: str
    contact_email: str
    contact_phone: str
    product_updates: bool = False


@dataclass
class Session:
    id: int
    owner: str
    title: str
    participant_email: str
    dial_in_phone: str
    producer_notes: str
    recording_status: str = "not_started"
    transcription_status: str = "pending"

    def card(self):
        return {
            "id": self.id,
            "title": self.title,
            "recording_status": self.recording_status,
            "transcription_status": self.transcription_status,
        }


class ContactForm(BaseModel):
    display_name: str
    contact_email: str
    contact_phone: str


class MeetingForm(BaseModel):
    title: str
    participant_email: str
    dial_in_phone: str
    producer_notes: str


class ProgressForm(BaseModel):
    recording_status: str
    transcription_status: str


class ChoiceForm(BaseModel):
    product_updates: bool


class Announcement(BaseModel):
    subject: str
    body: str


def require_session(number, owner):
    item = sessions.get(number)
    if item is None or item.owner != owner:
        raise HTTPException(404, "Meeting not found")
    return item


@app.post("/contact")
def create_contact(form: ContactForm, caller: str = Header(..., alias="X-User-Id")):
    previous = people.get(caller)
    enabled = previous.product_updates if previous else False
    people[caller] = Person(
        form.display_name, form.contact_email, form.contact_phone, enabled
    )
    logger.info("contact updated")
    return {"saved": True}


@app.get("/contact")
def contact_view(caller: str = Header(..., alias="X-User-Id")):
    person = people.get(caller)
    if person is None:
        raise HTTPException(404, "Contact not found")
    return {"display_name": person.display_name}


@app.post("/meetings")
def create_meeting(form: MeetingForm, caller: str = Header(..., alias="X-User-Id")):
    number = next(ids)
    item = Session(
        number, caller, form.title, form.participant_email,
        form.dial_in_phone, form.producer_notes,
    )
    sessions[number] = item
    logger.info("meeting created id=%d", number)
    return item.card()


@app.get("/meetings")
def meeting_index(caller: str = Header(..., alias="X-User-Id")):
    return {"meetings": [item.card() for item in sessions.values() if item.owner == caller]}


@app.get("/meetings/{meeting_id}")
def meeting_view(meeting_id: int, caller: str = Header(..., alias="X-User-Id")):
    return require_session(meeting_id, caller).card()


@app.post("/meetings/{meeting_id}/status")
def progress(
    meeting_id: int, form: ProgressForm,
    caller: str = Header(..., alias="X-User-Id"),
):
    item = require_session(meeting_id, caller)
    item.recording_status = form.recording_status
    item.transcription_status = form.transcription_status
    logger.info("meeting progress changed id=%d", meeting_id)
    return item.card()


@app.get("/preferences")
def choices(caller: str = Header(..., alias="X-User-Id")):
    person = people.get(caller)
    return {"product_updates": person.product_updates if person else False}


@app.put("/preferences")
def save_choices(form: ChoiceForm, caller: str = Header(..., alias="X-User-Id")):
    person = people.get(caller)
    if person is None:
        # A caller may set a preference before adding contact details.
        person = Person("", "", "", form.product_updates)
        people[caller] = person
    else:
        person.product_updates = form.product_updates
    logger.info("product update preference saved")
    return {"product_updates": person.product_updates}


@app.post("/admin/product-update")
def announce(form: Announcement):
    deliveries = 0
    for person in people.values():
        if person.product_updates and person.contact_email:
            send_email(person.contact_email, form.subject, form.body)
            deliveries += 1
    logger.info("product update sent count=%d", deliveries)
    return {"sent": deliveries}
