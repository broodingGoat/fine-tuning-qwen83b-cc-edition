import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")
serial = itertools.count(1)
records = {}


class ImportedEntry(BaseModel):
    client_name: str
    case_summary: str
    contact_email: str
    reminder_phone: str
    newsletter_opt_in: bool = False


class ImportBatch(BaseModel):
    entries: list[ImportedEntry]


class NewsletterChoice(BaseModel):
    newsletter_opt_in: bool


def find(intake_id, user_id):
    row = records.get(intake_id)
    if row is None or row["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Intake not found")
    return row


def public(row):
    return {key: row[key] for key in (
        "id", "client_name", "case_summary", "contact_email",
        "reminder_phone", "newsletter_opt_in"
    )}


@app.post("/intakes/import")
def import_intakes(batch: ImportBatch, user_id: str = Header(alias="X-User-Id")):
    ids = []
    for item in batch.entries:
        intake_id = next(serial)
        records[intake_id] = {
            "id": intake_id,
            "owner": user_id,
            "client_name": item.client_name,
            "case_summary": item.case_summary,
            "contact_email": item.contact_email,
            "reminder_phone": item.reminder_phone,
            "newsletter_opt_in": item.newsletter_opt_in,
        }
        ids.append(intake_id)
    properties = {"count": len(ids)}
    if batch.entries:
        properties["reminder_phone"] = batch.entries[0].reminder_phone
    integrations.track("intake_import", properties)
    log.info("intake import count=%d", len(ids))
    return {"ids": ids, "imported_count": len(ids)}


@app.get("/intakes/export")
def export_intakes(user_id: str = Header(alias="X-User-Id")):
    return {"entries": [public(row) for row in records.values()
                        if row["owner"] == user_id]}


@app.get("/intakes/{intake_id}")
def view_intake(intake_id: int, user_id: str = Header(alias="X-User-Id")):
    return public(find(intake_id, user_id))


@app.get("/intakes/{intake_id}/newsletter")
def read_choice(intake_id: int, user_id: str = Header(alias="X-User-Id")):
    row = find(intake_id, user_id)
    return {"id": intake_id, "newsletter_opt_in": row["newsletter_opt_in"]}


@app.put("/intakes/{intake_id}/newsletter")
def save_choice(intake_id: int, choice: NewsletterChoice,
                user_id: str = Header(alias="X-User-Id")):
    row = find(intake_id, user_id)
    row["newsletter_opt_in"] = choice.newsletter_opt_in
    log.info("newsletter choice updated intake=%d", intake_id)
    return {"id": intake_id, "newsletter_opt_in": row["newsletter_opt_in"]}


@app.post("/intakes/{intake_id}/reminder")
def remind(intake_id: int, user_id: str = Header(alias="X-User-Id")):
    row = find(intake_id, user_id)
    integrations.send_sms(row["reminder_phone"], "Your case-progress reminder.")
    log.info("reminder sent intake=%d", intake_id)
    return {"id": intake_id, "sent": True}


@app.delete("/intakes/{intake_id}")
def remove(intake_id: int, user_id: str = Header(alias="X-User-Id")):
    find(intake_id, user_id)
    del records[intake_id]
    log.info("intake removed id=%d", intake_id)
    return {"deleted": True}


@app.post("/admin/newsletter/send")
def send_newsletter():
    sent = 0
    for row in records.values():
        if row["newsletter_opt_in"]:
            integrations.send_email(
                row["contact_email"], "Firm newsletter", "Firm news and updates."
            )
            sent += 1
    log.info("newsletter batch sent=%d", sent)
    return {"sent_count": sent}
