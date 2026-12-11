import itertools
import logging

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
numbers = itertools.count(1)
roster = {}
deleted_rows = {}


def fail(code, text):
    return JSONResponse({"error": text}, status_code=code)


def require_user(uid):
    return None if uid else fail(400, "X-User-Id required")


def entry(number, uid):
    candidate = roster.get(number)
    if candidate is None or candidate["owner_id"] != uid:
        return None
    return candidate


async def payload(request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else {}
    except (ValueError, UnicodeDecodeError):
        return {}


@app.post("/roster/import")
async def ingest(request: Request, x_user_id: str | None = Header(None)):
    if response := require_user(x_user_id):
        return response
    body = await payload(request)
    expected = {"child_name": str, "age": int, "parent_phone": str, "season": str}
    if any(type(body.get(field)) is not kind for field, kind in expected.items()):
        return fail(400, "Invalid input")
    if body["season"] not in {"spring", "summer"}:
        return fail(400, "season must be one of: spring, summer")
    number = next(numbers)
    roster[number] = dict(
        id=number, owner_id=x_user_id, child_name=body["child_name"],
        age=body["age"], parent_phone=body["parent_phone"],
        season=body["season"], offers_opt_in=False, closed=False,
    )
    logger.info("imported roster id %s", number)
    return {"id": number}


@app.get("/roster")
def index(x_user_id: str | None = Header(None)):
    if response := require_user(x_user_id):
        return response
    players = []
    for item in roster.values():
        if item["owner_id"] == x_user_id:
            players.append({
                "id": item["id"], "child_name": item["child_name"],
                "age": item["age"], "season": item["season"],
            })
    logger.info("listed roster")
    return {"players": players}


@app.get("/roster/{id}/offers-choice")
def choice(id: int, x_user_id: str | None = Header(None)):
    if response := require_user(x_user_id):
        return response
    item = entry(id, x_user_id)
    if item is None:
        return fail(404, "Not found")
    return {"id": id, "offers_opt_in": item["offers_opt_in"]}


@app.put("/roster/{id}/offers-choice")
async def change_choice(id: int, request: Request, x_user_id: str | None = Header(None)):
    if response := require_user(x_user_id):
        return response
    item = entry(id, x_user_id)
    if item is None:
        return fail(404, "Not found")
    body = await payload(request)
    if type(body.get("offers_opt_in")) is not bool:
        return fail(400, "Invalid input")
    item["offers_opt_in"] = body["offers_opt_in"]
    logger.info("changed offer choice for roster id %s", id)
    return {"id": id, "offers_opt_in": item["offers_opt_in"]}


@app.post("/roster/{id}/close")
def mark_closed(id: int, x_user_id: str | None = Header(None)):
    if response := require_user(x_user_id):
        return response
    item = entry(id, x_user_id)
    if item is None:
        return fail(404, "Not found")
    if item["closed"]:
        return fail(409, "Entry already closed")
    item["closed"] = True
    logger.info("closed roster id %s", id)
    return {"id": id, "status": "closed"}


@app.delete("/roster/{id}")
def remove(id: int, x_user_id: str | None = Header(None)):
    if response := require_user(x_user_id):
        return response
    if entry(id, x_user_id) is None:
        return fail(404, "Not found")
    deleted_rows[id] = roster.pop(id)
    logger.info("deleted roster id %s", id)
    return {"id": id, "status": "deleted"}


@app.get("/admin/roster")
def admin_export():
    logger.info("exported roster")
    return {
        "players": list(map(dict, roster.values()))
        + list(map(dict, deleted_rows.values()))
    }


@app.post("/admin/offers/dispatch")
def send_offers():
    eligible = [
        item for item in roster.values()
        if item["offers_opt_in"] is True and item["closed"] is False
    ]
    for item in eligible:
        integrations.send_sms(item["parent_phone"], "Club equipment offer")
    logger.info("dispatched offers count %s", len(eligible))
    return {"sent": len(eligible)}
