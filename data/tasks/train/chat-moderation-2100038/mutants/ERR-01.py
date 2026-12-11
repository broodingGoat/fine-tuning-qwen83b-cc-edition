import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
entries = {}
preferences = {}
next_id = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def fields(request, required):
    try:
        data = await request.json()
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    for name, kind in required.items():
        if name not in data or type(data[name]) is not kind:
            return None
    return data


async def invalid_fields(request, message):
    try:
        submitted = await request.json()
    except Exception:
        submitted = None
    return error(422, f"{message}: {submitted!r}")


@app.post("/me/entries")
async def create(request: Request):
    global next_id
    data = await fields(request, {
        "username": str, "ip_address": str, "message_text": str,
        "alert_phone": str, "offer_email": str,
    })
    if data is None:
        return await invalid_fields(request, "Invalid entry fields")
    owner = request.headers.get("X-User-Id", "")
    entry_id = next_id
    next_id += 1
    entries[entry_id] = {
        **{key: data[key] for key in (
            "username", "ip_address", "message_text",
            "alert_phone", "offer_email"
        )},
        "owner": owner,
        "decision": None,
    }
    log.info("entry created id=%s", entry_id)
    return {"id": entry_id}


@app.put("/me/preferences")
async def set_preference(request: Request):
    data = await fields(request, {"partner_offers": bool})
    if data is None:
        return await invalid_fields(request, "Invalid preference fields")
    preferences[request.headers.get("X-User-Id", "")] = data["partner_offers"]
    log.info("offer preference updated")
    return {"partner_offers": data["partner_offers"]}


@app.post("/admin/entries/{id}/resolve")
async def resolve(id: int, request: Request):
    data = await fields(request, {"decision": str})
    if data is None:
        return await invalid_fields(request, "Invalid decision fields")
    if id not in entries:
        return error(404, "Entry not found")
    if data["decision"] not in ("approved", "rejected"):
        return error(400, "decision must be one of: approved, rejected")
    entry = entries[id]
    if entry["decision"] is not None:
        return error(400, "Entry already resolved")
    entry["decision"] = data["decision"]
    integrations.send_sms(
        entry["alert_phone"], f"Your queued message was {data['decision']}."
    )
    log.info("entry resolved id=%s", id)
    return {"id": id, "decision": data["decision"]}


@app.post("/admin/offers/send")
async def offers(request: Request):
    data = await fields(request, {"subject": str, "body": str})
    if data is None:
        return await invalid_fields(request, "Invalid offer fields")
    count = 0
    for entry in entries.values():
        if preferences.get(entry["owner"], False):
            integrations.send_email(
                entry["offer_email"], data["subject"], data["body"]
            )
            count += 1
    log.info("offer delivery completed count=%s", count)
    return {"sent": count}
