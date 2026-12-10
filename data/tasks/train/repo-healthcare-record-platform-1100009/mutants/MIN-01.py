import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
records = {}
record_ids = itertools.count(1)
update_ids = itertools.count(1)


class NewRecord(BaseModel):
    owner_user_id: str
    full_name: str
    city: str
    birth_date: str
    mobile_phone: str
    emergency_contact_phone: str
    dietary_needs: str
    care_notes: str


class Contact(BaseModel):
    city: str
    mobile_phone: str
    emergency_contact_phone: str


class NewUpdate(BaseModel):
    update_text: str


def owned_record(record_id, user_id):
    record = records.get(record_id)
    if record is None or record["owner_user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Record not found")
    return record


@app.post("/admin/records")
def create_record(body: NewRecord):
    rid = next(record_ids)
    records[rid] = {"record_id": rid, **body.model_dump(), "updates": []}
    log.info("record_created")
    return {"record_id": rid}


@app.get("/admin/records")
def staff_register():
    log.info("staff_register_viewed")
    return {"records": list(records.values())}


@app.get("/records")
def summaries(x_user_id: str = Header(alias="X-User-Id")):
    log.info("record_summaries_viewed")
    return {
        "records": [
            {
                "record_id": row["record_id"],
                "full_name": row["full_name"],
                "city": row["city"],
                "birth_date": row["birth_date"],
                "dietary_needs": row["dietary_needs"],
            }
            for row in records.values()
            if row["owner_user_id"] == x_user_id
        ]
    }


@app.get("/records/{record_id}")
def detail(record_id: int, x_user_id: str = Header(alias="X-User-Id")):
    row = owned_record(record_id, x_user_id)
    log.info("record_viewed")
    return {
        key: row[key]
        for key in (
            "record_id",
            "full_name",
            "city",
            "birth_date",
            "mobile_phone",
            "emergency_contact_phone",
            "dietary_needs",
            "care_notes",
        )
    }


@app.patch("/records/{record_id}/contact")
def change_contact(
    record_id: int, body: Contact, x_user_id: str = Header(alias="X-User-Id")
):
    row = owned_record(record_id, x_user_id)
    changes = body.model_dump()
    row.update(changes)
    log.info("record_contact_changed")
    return {"record_id": record_id, **changes}


@app.post("/records/{record_id}/updates")
def add_update(
    record_id: int, body: NewUpdate, x_user_id: str = Header(alias="X-User-Id")
):
    row = owned_record(record_id, x_user_id)
    update = {"update_id": next(update_ids), "update_text": body.update_text}
    row["updates"].append(update)
    integrations.send_sms(row["mobile_phone"], "A new care update is available.")
    integrations.track("care_update_added", {"count": 1})
    log.info("care_update_added")
    return {"record_id": record_id, **update}


@app.get("/records/{record_id}/updates")
def list_updates(record_id: int, x_user_id: str = Header(alias="X-User-Id")):
    row = owned_record(record_id, x_user_id)
    log.info("care_updates_viewed")
    return {"updates": list(row["updates"])}


@app.delete("/records/{record_id}")
def remove_record(record_id: int, x_user_id: str = Header(alias="X-User-Id")):
    owned_record(record_id, x_user_id)
    del records[record_id]
    log.info("record_removed")
    return {"deleted": True}
