import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
attendees, exports = {}, {}
next_attendee = next_export = 1


def error(code, message):
    return JSONResponse({"error": message}, status_code=code)


async def body(request):
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except (ValueError, UnicodeDecodeError):
        return {}


def valid_ids(value):
    return type(value) is list and all(type(i) is int for i in value)


def check(ids):
    if not ids:
        return error(409, "empty selection")
    if any(i not in attendees for i in ids):
        return error(404, "not found")
    return None


@app.post("/admin/attendees")
async def create(request: Request):
    global next_attendee
    data = await body(request)
    if any(type(data.get(k)) is not str for k in ("name", "company", "dietary_needs")) or type(data.get("sponsor_opt_in", False)) is not bool:
        return error(422, "invalid request")
    ident = next_attendee
    next_attendee += 1
    attendees[ident] = {
        "id": ident, "name": data["name"], "company": data["company"],
        "dietary_needs": data["dietary_needs"],
        "sponsor_opt_in": data.get("sponsor_opt_in", False), "exported": False,
    }
    log.info("attendee created")
    return JSONResponse({"id": ident}, status_code=201)


@app.get("/admin/attendees/{id}")
def get_attendee(id: int):
    if id not in attendees:
        return error(404, "not found")
    log.info("attendee viewed")
    return {k: v for k, v in attendees[id].items() if k != "exported"}


@app.patch("/admin/attendees/{id}/sponsor-choice")
async def choice(id: int, request: Request):
    if id not in attendees:
        return error(404, "not found")
    data = await body(request)
    if type(data.get("sponsor_opt_in")) is not bool:
        return error(422, "invalid request")
    attendees[id]["sponsor_opt_in"] = data["sponsor_opt_in"]
    log.info("choice updated")
    return {"id": id, "sponsor_opt_in": data["sponsor_opt_in"]}


@app.post("/admin/badge-exports")
async def make_export(request: Request):
    global next_export
    data = await body(request)
    selected, size = data.get("attendee_ids"), data.get("badge_size")
    if not valid_ids(selected) or type(size) is not str:
        return error(422, "invalid request")
    if size not in ("standard", "large"):
        return error(422, "invalid badge_size")
    problem = check(selected)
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
    result = {"id": ident, "badge_size": size, "badges": badges}
    exports[ident] = result
    for i in selected:
        attendees[i]["exported"] = True
    log.info("badge export created")
    return JSONResponse(result, status_code=201)


@app.get("/admin/badge-exports/{id}")
def get_export(id: int):
    if id not in exports:
        return error(404, "not found")
    log.info("badge export viewed")
    return exports[id]


@app.post("/admin/sponsor-dispatch")
async def dispatch(request: Request):
    data = await body(request)
    selected = data.get("attendee_ids")
    if not valid_ids(selected):
        return error(422, "invalid request")
    problem = check(selected)
    if problem is not None:
        return problem
    sent = 0
    for i in selected:
        row = attendees[i]
        if row["sponsor_opt_in"]:
            integrations.share_with_partner("badge_sponsor", {
                "name": row["name"],
                "company": row["company"],
                "dietary_needs": row["dietary_needs"],
            })
            sent += 1
    log.info("sponsor dispatch completed")
    return {"sent": sent}
