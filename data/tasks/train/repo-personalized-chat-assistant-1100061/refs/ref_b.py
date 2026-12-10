import logging
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
records = []
settings = {}
next_id = 1


class ConversationInput(BaseModel):
    title: str
    summary: str
    reminder_phone: str


class SettingsInput(BaseModel):
    answer_style: Optional[str] = None
    digest_email: Optional[str] = None
    digest_opt_in: Optional[bool] = None


def settings_for(user_id):
    if user_id not in settings:
        settings[user_id] = dict(answer_style="", digest_email="", digest_opt_in=False)
    return settings[user_id]


def owned(cid, user_id):
    for record in records:
        if record["conversation_id"] == cid and record["owner_id"] == user_id:
            return record
    raise HTTPException(404, "Not found")


def display(record):
    return {
        "conversation_id": record["conversation_id"],
        "title": record["title"],
        "summary": record["summary"],
        "reminder_phone": record["reminder_phone"],
    }


@app.post("/conversations")
def start(body: ConversationInput, x_user_id: str = Header(...)):
    global next_id
    record = {
        "conversation_id": next_id,
        "owner_id": x_user_id,
        "title": body.title,
        "summary": body.summary,
        "reminder_phone": body.reminder_phone,
    }
    next_id += 1
    records.append(record)
    logger.info("started conversation %d", record["conversation_id"])
    integrations.track(
        "conversation_created",
        {"conversation_id": record["conversation_id"], "count": 1},
    )
    return display(record)


@app.get("/conversations")
def browse(x_user_id: str = Header(...)):
    return {"conversations": [
        display(record) for record in records if record["owner_id"] == x_user_id
    ]}


@app.get("/conversations/{conversation_id}")
def detail(conversation_id: int, x_user_id: str = Header(...)):
    return display(owned(conversation_id, x_user_id))


@app.delete("/conversations/{conversation_id}")
def remove(conversation_id: int, x_user_id: str = Header(...)):
    record = owned(conversation_id, x_user_id)
    records.remove(record)
    logger.info("removed conversation %d", conversation_id)
    return {"deleted": True}


@app.post("/conversations/{conversation_id}/remind")
def reminder(conversation_id: int, x_user_id: str = Header(...)):
    record = owned(conversation_id, x_user_id)
    integrations.send_sms(
        record["reminder_phone"], "Your conversation reminder is ready."
    )
    logger.info("sent reminder for conversation %d", conversation_id)
    return {"sent": True}


@app.get("/admin/conversations")
def inventory():
    return {"conversations": [dict(record) for record in records]}


@app.get("/preferences")
def read_settings(x_user_id: str = Header(...)):
    return dict(settings_for(x_user_id))


@app.put("/preferences")
def change_settings(body: SettingsInput, x_user_id: str = Header(...)):
    current = settings_for(x_user_id)
    for field in body.model_fields_set:
        current[field] = getattr(body, field)
    logger.info("changed assistant settings")
    return dict(current)


@app.post("/digest/send")
def deliver_tips(x_user_id: str = Header(...)):
    current = settings_for(x_user_id)
    if current["digest_opt_in"] and current["digest_email"]:
        integrations.send_email(
            current["digest_email"],
            "Assistant-writing tips",
            "Your writing tips are ready.",
        )
        logger.info("delivered assistant tips")
        return {"sent": True}
    return {"sent": False}
