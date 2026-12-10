import logging

from fastapi import FastAPI, Header
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")

profiles = {}
entries = []
choices = {}
next_entry_id = 1

SUBJECT = "Weekly journaling note"
BODY = "Take a moment to journal this week."


class ProfileInput(BaseModel):
    display_name: str
    email: str
    mobile_phone: str
    date_of_birth: str


class EntryInput(BaseModel):
    mood_label: str
    reflection: str
    therapist_note: str


class ChoiceInput(BaseModel):
    enabled: bool


@app.put("/profile")
def save_profile(data: ProfileInput, x_user_id: str = Header()):
    profiles[x_user_id] = data.model_dump()
    log.info("profile saved")
    return {"saved": True}


@app.post("/mood-entries")
def add_entry(data: EntryInput, x_user_id: str = Header()):
    global next_entry_id
    entry_id = next_entry_id
    next_entry_id += 1
    entries.append(
        {"entry_id": entry_id, "user_id": x_user_id, **data.model_dump()}
    )
    log.info("mood entry created")
    return {"entry_id": entry_id, "mood_label": data.mood_label}


@app.get("/notification-dashboard")
def dashboard(x_user_id: str = Header()):
    latest = next(
        (entry for entry in reversed(entries) if entry["user_id"] == x_user_id),
        None,
    )
    person = profiles.get(x_user_id)
    result = {
        "display_name": person["display_name"] if person else None,
        "latest_mood_label": latest["mood_label"] if latest else None,
        "weekly_email_enabled": choices.get(x_user_id, False),
    }
    if person:
        result["email"] = person["email"]
    if latest:
        result["reflection"] = latest["reflection"]
        result["therapist_note"] = latest["therapist_note"]
    return result


@app.put("/weekly-email-choice")
def set_choice(data: ChoiceInput, x_user_id: str = Header()):
    choices[x_user_id] = data.enabled
    log.info("weekly email choice updated")
    return {"weekly_email_enabled": data.enabled}


@app.get("/weekly-email-choice")
def get_choice(x_user_id: str = Header()):
    return {"weekly_email_enabled": choices.get(x_user_id, False)}


@app.post("/admin/weekly-email-job")
def weekly_job():
    sent = 0
    for user_id, person in profiles.items():
        if choices.get(user_id, False):
            integrations.send_email(
                to=person["email"], subject=SUBJECT, body=BODY
            )
            sent += 1
    log.info("weekly email job completed")
    return {"sent": sent}
