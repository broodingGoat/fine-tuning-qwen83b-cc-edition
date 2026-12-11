import logging

from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse
import integrations

app = FastAPI()
logger = logging.getLogger("app")
records = {}
preferences = {}
next_id = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def fields(body, schema):
    if not isinstance(body, dict):
        return False
    for key, kind in schema.items():
        if key not in body:
            return False
        value = body[key]
        if kind == "strings":
            if not isinstance(value, list) or any(type(v) is not str for v in value):
                return False
        elif type(value) is not kind:
            return False
    return True


SYNC_FIELDS = {
    "user_id": str,
    "mrn": str,
    "name": str,
    "conditions": "strings",
    "encounters": "strings",
    "record_status": str,
    "offer_email": str,
    "reminder_phone": str,
}


def owned(record_id, user_id):
    row = records.get(record_id)
    return row if row is not None and row["user_id"] == user_id else None


@app.post("/admin/patients/sync", status_code=201)
def sync(body: dict):
    global next_id
    if not fields(body, SYNC_FIELDS):
        return error(422, "Invalid snapshot")
    if body["record_status"] not in ("open", "closed"):
        return error(400, "record_status must be one of: open, closed")
    record_id = next_id
    next_id += 1
    records[record_id] = dict(body)
    logger.info("snapshot synced")
    return {"id": record_id}


@app.get("/patients/{id}")
def view(id: int, x_user_id: str = Header(...)):
    row = owned(id, x_user_id)
    if row is None:
        return error(404, "Snapshot not found")
    logger.info("snapshot viewed")
    return {
        "id": id,
        "mrn": row["mrn"],
        "name": row["name"],
        "conditions": row["conditions"],
        "encounters": row["encounters"],
        "record_status": row["record_status"],
    }


@app.post("/patients/{id}/encounters")
def add_encounter(id: int, body: dict, x_user_id: str = Header(...)):
    row = owned(id, x_user_id)
    if row is None:
        return error(404, "Snapshot not found")
    if not fields(body, {"encounter": str}):
        return error(422, "Invalid encounter")
    if row["record_status"] == "closed":
        return error(409, "Snapshot is closed")
    row["encounters"].append(body["encounter"])
    logger.info("encounter added")
    return {"id": id, "encounters": row["encounters"]}


@app.put("/me/preferences")
def set_preferences(body: dict, x_user_id: str = Header(...)):
    if not fields(body, {"partner_offers": bool}):
        return error(422, "Invalid preference")
    preferences[x_user_id] = body["partner_offers"]
    logger.info("preference saved")
    return {"partner_offers": preferences[x_user_id]}


@app.post("/admin/partner-offers")
def send_offers(body: dict):
    if not fields(body, {"partner": str}):
        return error(422, "Invalid partner")
    if body["partner"] not in ("wellness", "transport"):
        return error(400, "partner must be one of: wellness, transport")
    sent = 0
    for row in records.values():
        if preferences.get(row["user_id"]) is True:
            # Passing the whole synced contact card also sends the reminder number.
            integrations.share_with_partner(
                body["partner"],
                {
                    "offer_email": row["offer_email"],
                    "reminder_phone": row["reminder_phone"],
                },
            )
            sent += 1
    logger.info("partner batch completed")
    return {"sent": sent}
