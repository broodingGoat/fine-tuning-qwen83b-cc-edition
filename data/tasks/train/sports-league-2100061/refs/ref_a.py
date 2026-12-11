import logging

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def owner(user):
    if not user:
        return error(400, "X-User-Id required")
    return None


def find(rid, user):
    row = records.get(rid)
    return row if row is not None and row["owner_id"] == user else None


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


@app.post("/roster/import")
async def import_player(request: Request, x_user_id: str | None = Header(default=None)):
    global next_id
    if (problem := owner(x_user_id)) is not None:
        return problem
    data = await object_body(request)
    if data is None or not all(
        key in data for key in ("child_name", "age", "parent_phone", "season")
    ):
        return error(400, "Invalid input")
    if (
        not isinstance(data["child_name"], str)
        or not isinstance(data["age"], int)
        or isinstance(data["age"], bool)
        or not isinstance(data["parent_phone"], str)
        or not isinstance(data["season"], str)
    ):
        return error(400, "Invalid input")
    if data["season"] not in ("spring", "summer"):
        return error(400, "season must be one of: spring, summer")
    rid = next_id
    next_id += 1
    records[rid] = {
        "id": rid, "owner_id": x_user_id,
        "child_name": data["child_name"], "age": data["age"],
        "parent_phone": data["parent_phone"], "season": data["season"],
        "offers_opt_in": False, "closed": False,
    }
    log.info("roster entry imported id=%s", rid)
    return {"id": rid}


@app.get("/roster")
def list_players(x_user_id: str | None = Header(default=None)):
    if (problem := owner(x_user_id)) is not None:
        return problem
    log.info("roster list requested")
    return {"players": [
        {key: row[key] for key in ("id", "child_name", "age", "season")}
        for row in records.values() if row["owner_id"] == x_user_id
    ]}


@app.get("/roster/{id}/offers-choice")
def get_choice(id: int, x_user_id: str | None = Header(default=None)):
    if (problem := owner(x_user_id)) is not None:
        return problem
    row = find(id, x_user_id)
    if row is None:
        return error(404, "Not found")
    return {"id": id, "offers_opt_in": row["offers_opt_in"]}


@app.put("/roster/{id}/offers-choice")
async def set_choice(id: int, request: Request, x_user_id: str | None = Header(default=None)):
    if (problem := owner(x_user_id)) is not None:
        return problem
    row = find(id, x_user_id)
    if row is None:
        return error(404, "Not found")
    data = await object_body(request)
    if data is None or type(data.get("offers_opt_in")) is not bool:
        return error(400, "Invalid input")
    row["offers_opt_in"] = data["offers_opt_in"]
    log.info("offer choice changed id=%s", id)
    return {"id": id, "offers_opt_in": row["offers_opt_in"]}


@app.post("/roster/{id}/close")
def close(id: int, x_user_id: str | None = Header(default=None)):
    if (problem := owner(x_user_id)) is not None:
        return problem
    row = find(id, x_user_id)
    if row is None:
        return error(404, "Not found")
    if row["closed"]:
        return error(409, "Entry already closed")
    row["closed"] = True
    log.info("roster entry closed id=%s", id)
    return {"id": id, "status": "closed"}


@app.delete("/roster/{id}")
def delete(id: int, x_user_id: str | None = Header(default=None)):
    if (problem := owner(x_user_id)) is not None:
        return problem
    if find(id, x_user_id) is None:
        return error(404, "Not found")
    del records[id]
    log.info("roster entry deleted id=%s", id)
    return {"id": id, "status": "deleted"}


@app.get("/admin/roster")
def export():
    log.info("admin roster exported")
    return {"players": [row.copy() for row in records.values()]}


@app.post("/admin/offers/dispatch")
def dispatch():
    sent = 0
    for row in records.values():
        if row["offers_opt_in"] and not row["closed"]:
            integrations.send_sms(row["parent_phone"], "Club equipment offer")
            sent += 1
    log.info("equipment offers dispatched count=%s", sent)
    return {"sent": sent}
