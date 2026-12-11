import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
app.state.quotes = {}
app.state.preferences = {}
app.state.next_id = 1
logger = logging.getLogger("app")
REQUIRED = ("name", "old_address", "new_address", "new_city", "phone", "move_size")
PUBLIC = ("id", "name", "old_address", "new_address", "new_city", "move_size", "status")


def failure(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def payload(request):
    try:
        result = await request.json()
        return result if isinstance(result, dict) else {}
    except (ValueError, UnicodeDecodeError):
        return {}


def valid_text_fields(data, names):
    return all(type(data.get(name)) is str for name in names)


def identity(request):
    return request.headers.get("X-User-Id") or None


def find_mine(request, number):
    item = app.state.quotes.get(number)
    return item if item and item["owner"] == identity(request) else None


@app.post("/quotes")
async def add(request: Request):
    owner = identity(request)
    if owner is None:
        return failure(400, "user header required")
    supplied = await payload(request)
    if not valid_text_fields(supplied, REQUIRED):
        return failure(400, "invalid quote fields")
    if supplied["move_size"] not in {"studio", "one_bedroom", "two_bedroom"}:
        return failure(400, "move_size must be one of: studio, one_bedroom, two_bedroom")
    number = app.state.next_id
    app.state.next_id = number + 1
    item = {field: supplied[field] for field in REQUIRED}
    item.update(id=number, owner=owner, status="draft")
    app.state.quotes[number] = item
    logger.info("created quote %d", number)
    return JSONResponse({"id": number}, status_code=201)


@app.get("/quotes/{quote_id}")
async def show(quote_id: int, request: Request):
    item = find_mine(request, quote_id)
    if item is None:
        return failure(404, "quote not found")
    return {field: item[field] for field in PUBLIC}


@app.put("/quotes/{quote_id}/destination")
async def revise(quote_id: int, request: Request):
    item = find_mine(request, quote_id)
    if item is None:
        return failure(404, "quote not found")
    new_values = await payload(request)
    if not valid_text_fields(new_values, ("new_address", "new_city")):
        return failure(400, "invalid destination fields")
    if item["status"] != "draft":
        return failure(400, "quote is finalized")
    for key in ("new_address", "new_city"):
        item[key] = new_values[key]
    logger.info("updated destination for quote %d", quote_id)
    return {"id": quote_id, "new_address": item["new_address"], "new_city": item["new_city"]}


@app.post("/quotes/{quote_id}/finalize")
async def finish(quote_id: int, request: Request):
    item = find_mine(request, quote_id)
    if item is None:
        return failure(404, "quote not found")
    if item["status"] != "draft":
        return failure(400, "quote is finalized")
    item["status"] = "finalized"
    logger.info("finalized quote %d", quote_id)
    return {"id": quote_id, "status": item["status"]}


@app.get("/me/preferences")
async def preference(request: Request):
    owner = identity(request)
    if owner is None:
        return failure(400, "user header required")
    return {"partner_offers": app.state.preferences.get(owner, None)}


@app.put("/me/preferences")
async def update_preference(request: Request):
    owner = identity(request)
    if owner is None:
        return failure(400, "user header required")
    values = await payload(request)
    choice = values.get("partner_offers")
    if not isinstance(choice, bool):
        return failure(400, "invalid preference")
    app.state.preferences[owner] = choice
    logger.info("updated offer preference")
    return {"partner_offers": choice}


@app.post("/admin/dispatch-offers")
async def run_dispatch():
    entries = [
        {"quote_id": item["id"], "new_city": item["new_city"]}
        for item in app.state.quotes.values()
        if app.state.preferences.get(item["owner"], None) is True
    ]
    for entry in entries:
        integrations.share_with_partner("welcome_offers", entry)
    logger.info("dispatched %d offers", len(entries))
    return {"sent": len(entries)}
