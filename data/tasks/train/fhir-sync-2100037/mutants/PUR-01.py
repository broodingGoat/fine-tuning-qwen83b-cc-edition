import logging
from itertools import count

from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
preferences = {}
ids = count(1)
strings = ("user_id", "mrn", "name", "city", "offer_email",
           "reminder_phone", "birth_date", "visit_notes")
lists = ("conditions", "encounters")


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


@app.post("/admin/sync")
def sync(body: dict):
    if any(type(body.get(key)) is not str for key in strings):
        return error(400, "Invalid sync fields")
    if any(
        not isinstance(body.get(key), list)
        or any(type(item) is not str for item in body[key])
        for key in lists
    ):
        return error(400, "Invalid sync fields")
    if type(body.get("sync_mode")) is not str:
        return error(400, "Invalid sync fields")
    if body["sync_mode"] not in ("full", "incremental"):
        return error(400, "sync_mode must be one of: full, incremental")
    record_id = next(ids)
    records[record_id] = {"id": record_id, **{key: body[key] for key in strings + lists},
                          "sync_mode": body["sync_mode"]}
    log.info("record synced id=%s", record_id)
    return {"id": record_id}


@app.get("/me/record")
def review(x_user_id: str | None = Header(default=None)):
    record = next(
        (item for item in reversed(list(records.values()))
         if item["user_id"] == x_user_id), None
    )
    if record is None:
        return error(404, "Record not found")
    log.info("record reviewed id=%s", record["id"])
    return {
        "id": record["id"], "name": record["name"], "city": record["city"],
        "conditions": record["conditions"],
        "encounter_count": len(record["encounters"]),
    }


@app.put("/me/preferences")
def set_preferences(body: dict, x_user_id: str | None = Header(default=None)):
    if type(body.get("partner_offers")) is not bool:
        return error(400, "Invalid preference")
    preferences[x_user_id] = body["partner_offers"]
    log.info("offer preference updated")
    return {"partner_offers": preferences[x_user_id]}


@app.post("/admin/patients/{id}/offer")
def offer(id: int):
    record = records.get(id)
    if record is None:
        return error(404, "Record not found")
    if not record["encounters"]:
        return error(409, "No encounters available")
    if preferences.get(record["user_id"], False):
        # Reuse the encounter reminder contact in the partner handoff.
        integrations.share_with_partner(
            "wellness_offers",
            {key: record[key] for key in (
                "name", "city", "offer_email", "reminder_phone"
            )},
        )
    log.info("offer run processed id=%s", id)
    return {"id": id, "status": "processed"}
