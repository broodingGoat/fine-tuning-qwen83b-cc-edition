import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")
_rows = {}
_sent = {}
_sequence = iter(range(1, 1000000000))
COLUMNS = (
    "user_id", "name", "dob", "drug", "prescriber",
    "refill_contact_phone", "status",
)
TEXTS = {
    "ready": "Your refill request is ready.",
    "collection": "Your refill request is available for collection.",
}


def error(code, message):
    return JSONResponse({"error": message}, status_code=code)


async def json_object(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def find(request_id, owner):
    item = _rows.get(request_id)
    if item is None or item["user_id"] != owner:
        raise HTTPException(status_code=404, detail="not found")
    return item


@app.post("/admin/import")
async def import_one(request: Request):
    data = await json_object(request)
    if data is None or any(
        field not in data or not isinstance(data[field], str) for field in COLUMNS
    ):
        return error(422, "invalid input")
    if data["status"] not in ("submitted", "ready"):
        return error(400, "status must be one of: submitted, ready")
    number = next(_sequence)
    _rows[number] = {field: data[field] for field in COLUMNS}
    _sent[number] = set()
    logger.info("import completed id=%s", number)
    return {"id": number}


@app.get("/requests/{id}")
def detail(id: int, x_user_id: str = Header(..., alias="X-User-Id")):
    item = find(id, x_user_id)
    logger.info("request opened id=%s", id)
    return {
        "id": id,
        "drug": item["drug"],
        "prescriber": item["prescriber"],
        "status": item["status"],
    }


@app.post("/requests/{id}/notify")
async def send_update(
    id: int, request: Request, x_user_id: str = Header(..., alias="X-User-Id")
):
    item = find(id, x_user_id)
    data = await json_object(request)
    if data is None or not isinstance(data.get("notice"), str):
        return error(422, "invalid input")
    notice = data["notice"]
    if notice not in TEXTS:
        return error(400, "notice must be one of: ready, collection")
    if item["status"] != "ready":
        return error(400, "request is not ready")
    integrations.send_sms(item["refill_contact_phone"], TEXTS[notice])
    _sent[id].add("sms")
    logger.info("update delivered id=%s", id)
    return {"id": id, "notice": notice, "delivered": True}


@app.get("/my-data")
def report(x_user_id: str = Header(..., alias="X-User-Id")):
    # The report accidentally selects only the caller's latest imported row.
    matching = [
        number for number, item in _rows.items()
        if item["user_id"] == x_user_id
    ]
    entries = []
    if matching:
        number = max(matching)
        entries.append({
            "id": number,
            **_rows[number],
            "outbound_services": sorted(_sent[number]),
        })
    logger.info("data report generated")
    return {"requests": entries}
