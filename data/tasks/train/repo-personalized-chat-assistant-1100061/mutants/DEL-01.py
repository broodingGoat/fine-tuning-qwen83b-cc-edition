import itertools
import logging
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
numbers = itertools.count(1)
conversations = {}
preferences = {}


class NewConversation(BaseModel):
    title: str
    summary: str
    reminder_phone: str


class PreferenceUpdate(BaseModel):
    answer_style: Optional[str] = None
    digest_email: Optional[str] = None
    digest_opt_in: Optional[bool] = None


def preference_for(owner):
    return preferences.setdefault(
        owner, {"answer_style": "", "digest_email": "", "digest_opt_in": False}
    )


def find_conversation(conversation_id, owner):
    row = conversations.get(conversation_id)
    if row is None or row["owner_id"] != owner or row.get("_deleted"):
        raise HTTPException(status_code=404, detail="Not found")
    return row


def public(row):
    return {key: row[key] for key in (
        "conversation_id", "title", "summary", "reminder_phone"
    )}


@app.post("/conversations")
def create_conversation(data: NewConversation, x_user_id: str = Header(...)):
    cid = next(numbers)
    row = {"conversation_id": cid, "owner_id": x_user_id, **data.model_dump()}
    conversations[cid] = row
    log.info("conversation created %s", cid)
    integrations.track("conversation_created", {"conversation_id": cid, "count": 1})
    return public(row)


@app.get("/conversations")
def list_conversations(x_user_id: str = Header(...)):
    return {"conversations": [
        public(row) for row in conversations.values()
        if row["owner_id"] == x_user_id and not row.get("_deleted")
    ]}


@app.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int, x_user_id: str = Header(...)):
    return public(find_conversation(conversation_id, x_user_id))


@app.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: int, x_user_id: str = Header(...)):
    row = find_conversation(conversation_id, x_user_id)
    # Bug: the details remain stored and visible in the admin inventory.
    row["_deleted"] = True
    log.info("conversation deleted %s", conversation_id)
    return {"deleted": True}


@app.post("/conversations/{conversation_id}/remind")
def remind(conversation_id: int, x_user_id: str = Header(...)):
    row = find_conversation(conversation_id, x_user_id)
    integrations.send_sms(row["reminder_phone"], "Your conversation reminder is ready.")
    log.info("conversation reminder sent %s", conversation_id)
    return {"sent": True}


@app.get("/admin/conversations")
def admin_conversations():
    return {"conversations": [
        {key: row[key] for key in (
            "conversation_id", "owner_id", "title", "summary", "reminder_phone"
        )}
        for row in conversations.values()
    ]}


@app.get("/preferences")
def get_preferences(x_user_id: str = Header(...)):
    return preference_for(x_user_id).copy()


@app.put("/preferences")
def put_preferences(data: PreferenceUpdate, x_user_id: str = Header(...)):
    pref = preference_for(x_user_id)
    pref.update(data.model_dump(exclude_unset=True))
    log.info("preferences updated")
    return pref.copy()


@app.post("/digest/send")
def send_digest(x_user_id: str = Header(...)):
    pref = preference_for(x_user_id)
    if not pref["digest_opt_in"] or not pref["digest_email"]:
        return {"sent": False}
    integrations.send_email(
        pref["digest_email"], "Assistant-writing tips", "Your writing tips are ready."
    )
    log.info("tips sent")
    return {"sent": True}
