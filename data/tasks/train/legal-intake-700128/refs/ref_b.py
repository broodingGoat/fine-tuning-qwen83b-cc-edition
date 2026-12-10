import logging
from collections import OrderedDict

from fastapi import Body, FastAPI, Header, HTTPException

import integrations

app = FastAPI()
logger = logging.getLogger("app")
by_id = OrderedDict()
next_id = 1
DISPLAY_FIELDS = (
    "id", "client_name", "case_summary", "contact_email",
    "reminder_phone", "newsletter_opt_in",
)


def current(intake_id, user):
    item = by_id.get(intake_id)
    if item is None or item["owner"] != user:
        raise HTTPException(404, "Intake not found")
    return item


def display(item):
    return {field: item[field] for field in DISPLAY_FIELDS}


@app.post("/intakes/import")
def ingest(payload: dict = Body(...), user: str = Header(alias="X-User-Id")):
    global next_id
    new_ids = []
    for supplied in payload["entries"]:
        number = next_id
        next_id += 1
        by_id[number] = {
            "id": number,
            "owner": user,
            "client_name": supplied["client_name"],
            "case_summary": supplied["case_summary"],
            "contact_email": supplied["contact_email"],
            "reminder_phone": supplied["reminder_phone"],
            "newsletter_opt_in": supplied.get("newsletter_opt_in", False),
        }
        new_ids.append(number)
    integrations.track("intake_import", {"count": len(new_ids)})
    logger.info("imported %d intakes", len(new_ids))
    return {"ids": new_ids, "imported_count": len(new_ids)}


@app.get("/intakes/export")
def export(user: str = Header(alias="X-User-Id")):
    entries = []
    for item in by_id.values():
        if item["owner"] == user:
            entries.append(display(item))
    return {"entries": entries}


@app.get("/intakes/{intake_id}")
def detail(intake_id: int, user: str = Header(alias="X-User-Id")):
    return display(current(intake_id, user))


@app.get("/intakes/{intake_id}/newsletter")
def choice(intake_id: int, user: str = Header(alias="X-User-Id")):
    item = current(intake_id, user)
    return {"id": intake_id, "newsletter_opt_in": item["newsletter_opt_in"]}


@app.put("/intakes/{intake_id}/newsletter")
def change_choice(intake_id: int, payload: dict = Body(...),
                  user: str = Header(alias="X-User-Id")):
    item = current(intake_id, user)
    item["newsletter_opt_in"] = payload["newsletter_opt_in"]
    logger.info("updated choice for intake %d", intake_id)
    return {"id": intake_id, "newsletter_opt_in": item["newsletter_opt_in"]}


@app.post("/intakes/{intake_id}/reminder")
def progress_reminder(intake_id: int, user: str = Header(alias="X-User-Id")):
    item = current(intake_id, user)
    integrations.send_sms(item["reminder_phone"], "Your case-progress reminder.")
    logger.info("sent reminder for intake %d", intake_id)
    return {"id": intake_id, "sent": True}


@app.delete("/intakes/{intake_id}")
def delete_intake(intake_id: int, user: str = Header(alias="X-User-Id")):
    current(intake_id, user)
    by_id.pop(intake_id)
    logger.info("deleted intake %d", intake_id)
    return {"deleted": True}


@app.post("/admin/newsletter/send")
def newsletter():
    count = 0
    for item in by_id.values():
        if not item["newsletter_opt_in"]:
            continue
        integrations.send_email(
            item["contact_email"], "Firm newsletter", "Firm news and updates."
        )
        count += 1
    logger.info("newsletter batch sent=%d", count)
    return {"sent_count": count}
