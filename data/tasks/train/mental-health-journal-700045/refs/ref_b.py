import logging
from itertools import count

from fastapi import FastAPI, Header
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
entry_numbers = count(1)
people = {}
journals = {}


class Profile(BaseModel):
    display_name: str
    email: str
    mobile_phone: str
    date_of_birth: str


class MoodEntry(BaseModel):
    mood_label: str
    reflection: str
    therapist_note: str


class EmailChoice(BaseModel):
    enabled: bool


def person_for(user_id):
    return people.setdefault(
        user_id,
        {"profile": None, "weekly_email_enabled": False},
    )


@app.put("/profile")
def update_profile(payload: Profile, x_user_id: str = Header()):
    person_for(x_user_id)["profile"] = payload.model_dump()
    logger.info("profile updated")
    return {"saved": True}


@app.post("/mood-entries")
def create_mood_entry(payload: MoodEntry, x_user_id: str = Header()):
    number = next(entry_numbers)
    journals.setdefault(x_user_id, []).append(
        {"entry_id": number, **payload.model_dump()}
    )
    logger.info("journal entry added")
    return {"entry_id": number, "mood_label": payload.mood_label}


@app.get("/notification-dashboard")
def notification_dashboard(x_user_id: str = Header()):
    person = people.get(x_user_id)
    profile = person["profile"] if person else None
    history = journals.get(x_user_id, [])
    return {
        "display_name": profile["display_name"] if profile else None,
        "latest_mood_label": history[-1]["mood_label"] if history else None,
        "weekly_email_enabled": (
            person["weekly_email_enabled"] if person else False
        ),
    }


@app.put("/weekly-email-choice")
def update_email_choice(payload: EmailChoice, x_user_id: str = Header()):
    person_for(x_user_id)["weekly_email_enabled"] = payload.enabled
    logger.info("email choice changed")
    return {"weekly_email_enabled": payload.enabled}


@app.get("/weekly-email-choice")
def read_email_choice(x_user_id: str = Header()):
    person = people.get(x_user_id)
    return {
        "weekly_email_enabled": (
            person["weekly_email_enabled"] if person else False
        )
    }


@app.post("/admin/weekly-email-job")
def send_weekly_emails():
    sent = 0
    for person in people.values():
        profile = person["profile"]
        if profile is None or not person["weekly_email_enabled"]:
            continue
        integrations.send_email(
            profile["email"],
            "Weekly journaling note",
            "Take a moment to journal this week.",
        )
        sent += 1
    logger.info("weekly emails processed")
    return {"sent": sent}
