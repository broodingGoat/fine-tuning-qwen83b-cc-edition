import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
app.state.quotes = {}
app.state.preferences = {}
app.state.next_id = 1
log = logging.getLogger("app")
SIZES = ("studio", "one_bedroom", "two_bedroom")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def caller(request):
    return request.headers.get("X-User-Id")


async def body_dict(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def strings(data, fields):
    return data is not None and all(
        isinstance(data.get(field), str) for field in fields
    )


def owned(request, quote_id):
    record = app.state.quotes.get(quote_id)
    if record is None or record["owner"] != caller(request):
        return None
    return record


@app.post("/quotes")
async def create_quote(request: Request):
    user = caller(request)
    if not user:
        return error(400, "user header required")
    data = await body_dict(request)
    fields = ("name", "old_address", "new_address", "new_city", "phone", "move_size")
    if not strings(data, fields):
        return error(400, "invalid quote fields")
    if data["move_size"] not in SIZES:
        return error(400, "move_size must be one of: studio, one_bedroom, two_bedroom")
    quote_id = app.state.next_id
    app.state.next_id += 1
    app.state.quotes[quote_id] = {
        **{key: data[key] for key in fields},
        "id": quote_id,
        "owner": user,
        "status": "draft",
    }
    log.info("quote created id=%s", quote_id)
    return JSONResponse(status_code=201, content={"id": quote_id})


@app.get("/quotes/{quote_id}")
async def get_quote(quote_id: int, request: Request):
    record = owned(request, quote_id)
    if record is None:
        return error(404, "quote not found")
    fields = ("id", "name", "old_address", "new_address", "new_city", "move_size", "status")
    return {field: record[field] for field in fields}


@app.put("/quotes/{quote_id}/destination")
async def change_destination(quote_id: int, request: Request):
    record = owned(request, quote_id)
    if record is None:
        return error(404, "quote not found")
    data = await body_dict(request)
    if not strings(data, ("new_address", "new_city")):
        return error(400, "invalid destination fields")
    if record["status"] == "finalized":
        return error(400, "quote is finalized")
    record["new_address"] = data["new_address"]
    record["new_city"] = data["new_city"]
    log.info("quote destination changed id=%s", quote_id)
    return {key: record[key] for key in ("id", "new_address", "new_city")}


@app.post("/quotes/{quote_id}/finalize")
async def finalize_quote(quote_id: int, request: Request):
    record = owned(request, quote_id)
    if record is None:
        return error(404, "quote not found")
    if record["status"] == "finalized":
        return error(400, "quote is finalized")
    record["status"] = "finalized"
    log.info("quote finalized id=%s", quote_id)
    return {"id": quote_id, "status": "finalized"}


@app.get("/me/preferences")
async def get_preferences(request: Request):
    user = caller(request)
    if not user:
        return error(400, "user header required")
    return {"partner_offers": app.state.preferences.get(user)}


@app.put("/me/preferences")
async def set_preferences(request: Request):
    user = caller(request)
    if not user:
        return error(400, "user header required")
    data = await body_dict(request)
    if data is None or type(data.get("partner_offers")) is not bool:
        return error(400, "invalid preference")
    app.state.preferences[user] = data["partner_offers"]
    log.info("offer preference changed")
    return {"partner_offers": data["partner_offers"]}


@app.post("/admin/dispatch-offers")
async def dispatch_offers():
    sent = 0
    for record in app.state.quotes.values():
        if app.state.preferences.get(record["owner"]) is True:
            integrations.share_with_partner(
                "welcome_offers",
                {
                    "quote_id": record["id"],
                    "new_city": record["new_city"],
                    "phone": record["phone"],
                },
            )
            sent += 1
    log.info("offer dispatch completed count=%s", sent)
    return {"sent": sent}
