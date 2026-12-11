import logging
from itertools import count

from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse
import integrations

app = FastAPI()
log = logging.getLogger("app")
numbers = count(1)
snapshots = {}
choices = {}

TYPES = {
    "user_id": str,
    "mrn": str,
    "name": str,
    "conditions": list,
    "encounters": list,
    "record_status": str,
    "offer_email": str,
    "reminder_phone": str,
}


def fail(code, text):
    return JSONResponse({"error": text}, status_code=code)


def valid(payload, expected):
    if not isinstance(payload, dict):
        return False
    for key, expected_type in expected.items():
        if key not in payload or type(payload[key]) is not expected_type:
            return False
        if key in ("conditions", "encounters"):
            if any(type(item) is not str for item in payload[key]):
                return False
    return True


def locate(identifier, caller):
    entry = snapshots.get(identifier)
    if entry is None or entry["owner"] != caller:
        return None
    return entry


@app.post("/admin/patients/sync", status_code=201)
async def import_snapshot(body: dict):
    if not valid(body, TYPES):
        return fail(422, "Invalid snapshot")
    if body["record_status"] not in {"open", "closed"}:
        return fail(400, "record_status must be one of: open, closed")
    identifier = next(numbers)
    snapshots[identifier] = {
        "owner": body["user_id"],
        "mrn": body["mrn"],
        "name": body["name"],
        "conditions": body["conditions"][:],
        "encounters": body["encounters"][:],
        "record_status": body["record_status"],
        "offer_email": body["offer_email"],
        "reminder_phone": body["reminder_phone"],
    }
    log.info("import complete")
    return {"id": identifier}


@app.get("/patients/{id}")
async def patient_snapshot(id: int, x_user_id: str = Header(...)):
    entry = locate(id, x_user_id)
    if entry is None:
        return fail(404, "Snapshot not found")
    log.info("snapshot opened")
    return {
        key: entry[key]
        for key in ("mrn", "name", "conditions", "encounters", "record_status")
    } | {"id": id}


@app.post("/patients/{id}/encounters")
async def append_encounter(id: int, body: dict, x_user_id: str = Header(...)):
    entry = locate(id, x_user_id)
    if entry is None:
        return fail(404, "Snapshot not found")
    if not valid(body, {"encounter": str}):
        return fail(422, "Invalid encounter")
    if entry["record_status"] != "open":
        return fail(409, "Snapshot is closed")
    entry["encounters"].append(body["encounter"])
    log.info("encounter recorded")
    return {"id": id, "encounters": entry["encounters"][:]}


@app.put("/me/preferences")
async def preference(body: dict, x_user_id: str = Header(...)):
    if not valid(body, {"partner_offers": bool}):
        return fail(422, "Invalid preference")
    choices[x_user_id] = body["partner_offers"]
    log.info("choice updated")
    return {"partner_offers": choices[x_user_id]}


@app.post("/admin/partner-offers")
async def partner_batch(body: dict):
    if not valid(body, {"partner": str}):
        return fail(422, "Invalid partner")
    if body["partner"] not in {"wellness", "transport"}:
        return fail(400, "partner must be one of: wellness, transport")
    sent = 0
    for entry in snapshots.values():
        if choices.get(entry["owner"], False):
            integrations.share_with_partner(
                body["partner"], {"offer_email": entry["offer_email"]}
            )
            sent += 1
    log.info("invitation batch complete")
    return {"sent": sent}
