import logging

from fastapi import Body, FastAPI, Header
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")


class Store:
    def __init__(self):
        self.refills = {}
        self.choices = {}
        self.sequence = 0

    def add(self, owner, fields):
        self.sequence += 1
        self.refills[self.sequence] = dict(fields, id=self.sequence, owner=owner, status="pending")
        return self.sequence

    def find(self, rid, owner):
        entry = self.refills.get(rid)
        return entry if entry is not None and owner and entry["owner"] == owner else None


store = Store()
INPUT = ("name", "dob", "drug", "prescriber", "reminder_phone", "offer_email", "delivery")
DISPLAY = ("id", "drug", "prescriber", "delivery", "status")


def fail(status, text):
    return JSONResponse({"error": text}, status_code=status)


def strings(payload, keys):
    return isinstance(payload, dict) and all(type(payload.get(k)) is str for k in keys)


@app.post("/refills")
async def submit(payload: object = Body(...), x_user_id: str | None = Header(None)):
    if not x_user_id or not strings(payload, INPUT):
        return fail(422, "Invalid refill request")
    delivery = payload["delivery"]
    if delivery not in {"pickup", "courier"}:
        return fail(400, "delivery must be one of: pickup, courier")
    rid = store.add(x_user_id, {k: payload[k] for k in INPUT})
    logger.info("created refill %d", rid)
    return JSONResponse({"id": rid}, status_code=201)


@app.get("/refills/{id}")
async def display(id: int, x_user_id: str | None = Header(None)):
    entry = store.find(id, x_user_id)
    if entry is None:
        return fail(404, "Refill not found")
    logger.info("displayed refill %d", id)
    return {k: entry[k] for k in DISPLAY}


@app.post("/refills/{id}/complete")
async def finish(id: int, x_user_id: str | None = Header(None)):
    entry = store.find(id, x_user_id)
    if entry is None:
        return fail(404, "Refill not found")
    if entry["status"] == "complete":
        return fail(400, "Refill already complete")
    entry["status"] = "complete"
    integrations.send_sms(entry["reminder_phone"], "Your refill request is complete.")
    logger.info("completed refill %d", id)
    return {"id": id, "status": entry["status"]}


@app.put("/me/preferences")
async def choose(payload: object = Body(...), x_user_id: str | None = Header(None)):
    if not x_user_id or not isinstance(payload, dict) or type(payload.get("partner_offers")) is not bool:
        return fail(422, "Invalid preference")
    store.choices[x_user_id] = payload["partner_offers"]
    logger.info("updated offer choice")
    return {"partner_offers": store.choices[x_user_id]}


@app.post("/admin/partner-offers")
async def run_campaign(payload: object = Body(...)):
    if not strings(payload, ("campaign",)):
        return fail(422, "Invalid campaign")
    latest_by_owner = {}
    for entry in store.refills.values():
        latest_by_owner[entry["owner"]] = entry
    sent = 0
    for owner, entry in latest_by_owner.items():
        if store.choices.get(owner) is not True:
            continue
        integrations.share_with_partner(
            "refill_rewards",
            {"offer_email": entry["offer_email"], "campaign": payload["campaign"]},
        )
        sent += 1
    logger.info("ran offer campaign count=%d", sent)
    return {"sent": sent}
