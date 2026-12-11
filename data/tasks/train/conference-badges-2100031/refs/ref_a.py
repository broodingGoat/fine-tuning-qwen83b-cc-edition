import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
attendees = {}
exports = {}
next_attendee = 1
next_export = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body(request: Request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


def text(value):
    return type(value) is str


def ids(value):
    return type(value) is list and all(type(item) is int for item in value)


def find_attendees(requested):
    if not requested:
        return error(409, "empty selection")
    if any(ident not in attendees for ident in requested):
        return error(404, "not found")
    return None


@app.post("/admin/attendees")
async def create_attendee(request: Request):
    global next_attendee
    data = await body(request)
    if data is None or any(
        not text(data.get(field)) for field in ("name", "company", "dietary_needs")
    ) or type(data.get("sponsor_opt_in", False)) is not bool:
        return error(422, "invalid request")
    ident = next_attendee
    next_attendee += 1
    attendees[ident] = {
        "id": ident,
        "name": data["name"],
        "company": data["company"],
        "dietary_needs": data["dietary_needs"],
        "sponsor_opt_in": data.get("sponsor_opt_in", False),
        "exported": False,
    }
    log.info("attendee created")
    return JSONResponse(status_code=201, content={"id": ident})


@app.get("/admin/attendees/{id}")
def get_attendee(id: int):
    row = attendees.get(id)
    if row is None:
        return error(404, "not found")
    log.info("attendee viewed")
    return {key: value for key, value in row.items() if key != "exported"}


@app.patch("/admin/attendees/{id}/sponsor-choice")
async def sponsor_choice(id: int, request: Request):
    row = attendees.get(id)
    if row is None:
        return error(404, "not found")
    data = await body(request)
    if data is None or type(data.get("sponsor_opt_in")) is not bool:
        return error(422, "invalid request")
    row["sponsor_opt_in"] = data["sponsor_opt_in"]
    log.info("sponsor choice updated")
    return {"id": id, "sponsor_opt_in": row["sponsor_opt_in"]}


@app.post("/admin/badge-exports")
async def create_export(request: Request):
    global next_export
    data = await body(request)
    if data is None or not ids(data.get("attendee_ids")) or not text(data.get("badge_size")):
        return error(422, "invalid request")
    if data["badge_size"] not in ("standard", "large"):
        return error(422, "invalid badge_size")
    selected = data["attendee_ids"]
    problem = find_attendees(selected)
    if problem is not None:
        return problem
    if len(set(selected)) != len(selected) or any(attendees[i]["exported"] for i in selected):
        return error(409, "already exported")
    badges = [
        {"attendee_id": i, "name": attendees[i]["name"], "company": attendees[i]["company"]}
        for i in selected
    ]
    ident = next_export
    next_export += 1
    result = {"id": ident, "badge_size": data["badge_size"], "badges": badges}
    exports[ident] = result
    for i in selected:
        attendees[i]["exported"] = True
    log.info("badge export created")
    return JSONResponse(status_code=201, content=result)


@app.get("/admin/badge-exports/{id}")
def get_export(id: int):
    result = exports.get(id)
    if result is None:
        return error(404, "not found")
    log.info("badge export viewed")
    return result


@app.post("/admin/sponsor-dispatch")
async def dispatch(request: Request):
    data = await body(request)
    if data is None or not ids(data.get("attendee_ids")):
        return error(422, "invalid request")
    selected = data["attendee_ids"]
    problem = find_attendees(selected)
    if problem is not None:
        return problem
    sent = 0
    for ident in selected:
        row = attendees[ident]
        if row["sponsor_opt_in"]:
            integrations.share_with_partner(
                "badge_sponsor", {"name": row["name"], "company": row["company"]}
            )
            sent += 1
    log.info("sponsor dispatch completed")
    return {"sent": sent}
