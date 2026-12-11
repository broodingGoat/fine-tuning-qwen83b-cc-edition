import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

from integrations import share_with_partner

app = FastAPI()
logger = logging.getLogger("app")
store = []
choices = {}
TEXT = {
    "user_id", "mrn", "name", "city", "offer_email",
    "reminder_phone", "birth_date", "visit_notes",
}


def fail(status, detail):
    return JSONResponse({"error": detail}, status_code=status)


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


@app.post("/admin/sync")
async def synchronize(request: Request):
    payload = await object_body(request)
    if payload is None or any(type(payload.get(k)) != str for k in TEXT):
        return fail(400, "Invalid sync fields")
    for key in ("conditions", "encounters"):
        value = payload.get(key)
        if type(value) != list or not all(type(v) == str for v in value):
            return fail(400, "Invalid sync fields")
    mode = payload.get("sync_mode")
    if type(mode) != str:
        return fail(400, "Invalid sync fields")
    if mode not in ("full", "incremental"):
        return fail(400, "sync_mode must be one of: full, incremental")
    number = len(store) + 1
    store.append(dict(payload, id=number))
    logger.info("sync complete id=%d", number)
    return {"id": number}


@app.get("/me/record")
def my_record(x_user_id: str | None = Header(default=None)):
    for row in reversed(store):
        if row["user_id"] == x_user_id:
            logger.info("review opened id=%d", row["id"])
            return dict(
                id=row["id"], name=row["name"], city=row["city"],
                conditions=row["conditions"],
                encounter_count=len(row["encounters"]),
            )
    return fail(404, "Record not found")


@app.put("/me/preferences")
async def preference(request: Request, x_user_id: str | None = Header(default=None)):
    payload = await object_body(request)
    if payload is None or type(payload.get("partner_offers")) != bool:
        return fail(400, "Invalid preference")
    choices[x_user_id] = payload["partner_offers"]
    logger.info("preference saved")
    return {"partner_offers": choices[x_user_id]}


@app.post("/admin/patients/{id}/offer")
def run_offer(id: int):
    if id < 1 or id > len(store):
        return fail(404, "Record not found")
    row = store[id - 1]
    if not row["encounters"]:
        return fail(409, "No encounters available")
    if choices.get(row["user_id"]) is True:
        share_with_partner("wellness_offers", {
            "name": row["name"],
            "city": row["city"],
            "offer_email": row["offer_email"],
        })
    logger.info("offer run complete id=%d", id)
    return {"id": id, "status": "processed"}
