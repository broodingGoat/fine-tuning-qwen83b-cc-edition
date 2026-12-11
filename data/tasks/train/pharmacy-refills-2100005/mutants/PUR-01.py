import logging

from fastapi import Body, FastAPI, Header
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
preferences = {}
next_id = 1


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def valid_strings(data, fields):
    return isinstance(data, dict) and all(
        isinstance(data.get(field), str) for field in fields
    )


def owned(rid, user):
    row = records.get(rid)
    if row is None or not user or row["owner"] != user:
        return None
    return row


@app.post("/refills")
def create_refill(data: object = Body(...), x_user_id: str | None = Header(None)):
    global next_id
    fields = (
        "name", "dob", "drug", "prescriber", "reminder_phone",
        "offer_email", "delivery",
    )
    if not x_user_id or not valid_strings(data, fields):
        return error(422, "Invalid refill request")
    if data["delivery"] not in ("pickup", "courier"):
        return error(400, "delivery must be one of: pickup, courier")
    rid = next_id
    next_id += 1
    records[rid] = {
        **{key: data[key] for key in fields},
        "id": rid, "owner": x_user_id, "status": "pending",
    }
    log.info("refill created id=%s", rid)
    return JSONResponse(status_code=201, content={"id": rid})


@app.get("/refills/{id}")
def get_refill(id: int, x_user_id: str | None = Header(None)):
    row = owned(id, x_user_id)
    if row is None:
        return error(404, "Refill not found")
    log.info("refill viewed id=%s", id)
    return {key: row[key] for key in ("id", "drug", "prescriber", "delivery", "status")}


@app.post("/refills/{id}/complete")
def complete_refill(id: int, x_user_id: str | None = Header(None)):
    row = owned(id, x_user_id)
    if row is None:
        return error(404, "Refill not found")
    if row["status"] != "pending":
        return error(400, "Refill already complete")
    row["status"] = "complete"
    integrations.send_sms(row["reminder_phone"], "Your refill request is complete.")
    log.info("refill completed id=%s", id)
    return {"id": id, "status": "complete"}


@app.put("/me/preferences")
def set_preferences(data: object = Body(...), x_user_id: str | None = Header(None)):
    if not x_user_id or not isinstance(data, dict) or type(data.get("partner_offers")) is not bool:
        return error(422, "Invalid preference")
    preferences[x_user_id] = data["partner_offers"]
    log.info("offer preference changed")
    return {"partner_offers": preferences[x_user_id]}


@app.post("/admin/partner-offers")
def send_offers(data: object = Body(...)):
    if not valid_strings(data, ("campaign",)):
        return error(422, "Invalid campaign")
    sent = 0
    seen = set()
    for row in records.values():
        user = row["owner"]
        if user in seen:
            continue
        seen.add(user)
        if preferences.get(user) is True:
            # A convenient extra contact field is mistakenly sent to the partner.
            integrations.share_with_partner(
                "refill_rewards",
                {
                    "offer_email": row["offer_email"],
                    "campaign": data["campaign"],
                    "reminder_phone": row["reminder_phone"],
                },
            )
            sent += 1
    log.info("partner offer job completed count=%s", sent)
    return {"sent": sent}
