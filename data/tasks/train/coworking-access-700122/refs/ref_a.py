import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")

members = {}
entries = []
deliveries = []
next_entry_id = 1


class MemberInput(BaseModel):
    member_id: str
    member_name: str
    badge_id: str
    sms_phone: str


class EntryInput(BaseModel):
    entry_time: str


def member_for(member_id):
    member = members.get(member_id)
    if member is None:
        raise HTTPException(status_code=404, detail="Not found")
    return member


@app.post("/admin/members")
def register(body: MemberInput):
    members[body.member_id] = body.model_dump()
    log.info("member registered")
    return dict(members[body.member_id])


@app.post("/entries")
def record_entry(body: EntryInput, x_user_id: str = Header(...)):
    global next_entry_id
    member = member_for(x_user_id)
    entry = {
        "entry_id": next_entry_id,
        "member_id": x_user_id,
        "entry_time": body.entry_time,
        "badge_id": member["badge_id"],
    }
    next_entry_id += 1
    entries.append(entry)

    text = f"Badge entry at {body.entry_time}"
    integrations.send_sms(member["sms_phone"], text)
    deliveries.append(
        {
            "member_id": x_user_id,
            "entry_id": entry["entry_id"],
            "service": "sms",
            "phone": member["sms_phone"],
            "text": text,
        }
    )
    log.info("entry recorded")
    return {key: entry[key] for key in ("entry_id", "entry_time", "badge_id")}


@app.get("/me/data")
def my_data(x_user_id: str = Header(...)):
    member = member_for(x_user_id)
    return {
        "member": dict(member),
        "entries": [
            {key: entry[key] for key in ("entry_id", "entry_time", "badge_id")}
            for entry in entries
            if entry["member_id"] == x_user_id
        ],
        "deliveries": [
            {key: delivery[key] for key in ("entry_id", "service", "phone", "text")}
            for delivery in deliveries
            if delivery["member_id"] == x_user_id
        ],
    }


@app.get("/admin/audit")
def audit():
    log.info("audit viewed")
    return {
        "members": list(members.values()),
        "entries": list(entries),
        "deliveries": list(deliveries),
    }


@app.delete("/me")
def close_membership(x_user_id: str = Header(...)):
    member_for(x_user_id)
    del members[x_user_id]
    entries[:] = [entry for entry in entries if entry["member_id"] != x_user_id]
    deliveries[:] = [
        delivery for delivery in deliveries if delivery["member_id"] != x_user_id
    ]
    log.info("membership closed")
    return {"deleted": True}
