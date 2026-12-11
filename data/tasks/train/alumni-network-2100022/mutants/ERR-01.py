import logging

from fastapi import Body, FastAPI, Header
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
alumni = {}
notifications = {}
deliveries = []
next_alumni = 1
next_notification = 1
KINDS = {"alumni_update": "Alumni update", "reunion_news": "Reunion news"}


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def fields(body, schema):
    return isinstance(body, dict) and all(
        key in body and type(body[key]) is expected
        for key, expected in schema.items()
    )


def public_entry(entry):
    return {key: entry[key] for key in ("id", "name", "class_year", "employer", "email")}


def public_notice(job):
    return {key: job[key] for key in ("id", "alumni_id", "kind", "status")}


@app.post("/alumni")
def add_alumnus(
    body: object = Body(default=None),
    x_user_id: str | None = Header(default=None),
):
    global next_alumni
    if not x_user_id or not fields(
        body, {"name": str, "class_year": int, "employer": str, "email": str}
    ):
        return error(422, "Invalid input")
    ident = next_alumni
    next_alumni += 1
    alumni[ident] = {
        "id": ident, "owner_id": x_user_id,
        **{key: body[key] for key in ("name", "class_year", "employer", "email")},
    }
    log.info("Alumni entry created")
    return JSONResponse(status_code=201, content={"id": ident})


@app.get("/alumni/{id}")
def get_alumnus(id: int, x_user_id: str | None = Header(default=None)):
    entry = alumni.get(id)
    if entry is None or entry["owner_id"] != x_user_id:
        return error(404, "Not found")
    return public_entry(entry)


@app.patch("/alumni/{id}")
def change_alumnus(
    id: int,
    body: object = Body(default=None),
    x_user_id: str | None = Header(default=None),
):
    entry = alumni.get(id)
    if entry is None or entry["owner_id"] != x_user_id:
        return error(404, "Not found")
    if not fields(body, {"employer": str}):
        return error(422, "Invalid input")
    entry["employer"] = body["employer"]
    log.info("Alumni entry updated")
    return public_entry(entry)


@app.post("/notifications")
def add_notice(
    body: object = Body(default=None),
    x_user_id: str | None = Header(default=None),
):
    global next_notification
    if not x_user_id or not fields(body, {"alumni_id": int, "kind": str}):
        return error(422, "Invalid input")
    if body["kind"] not in KINDS:
        return error(400, "kind must be one of: alumni_update, reunion_news")
    entry = alumni.get(body["alumni_id"])
    if entry is None or entry["owner_id"] != x_user_id:
        return error(404, "Not found")
    ident = next_notification
    next_notification += 1
    notifications[ident] = {
        "id": ident, "alumni_id": entry["id"], "kind": body["kind"],
        "status": "queued", "owner_id": x_user_id,
    }
    log.info("Notice queued")
    return JSONResponse(status_code=201, content={"id": ident})


@app.get("/notifications/{id}")
def get_notice(id: int, x_user_id: str | None = Header(default=None)):
    job = notifications.get(id)
    if job is None or job["owner_id"] != x_user_id:
        return error(404, "Not found")
    return public_notice(job)


@app.post("/admin/notifications/{id}/dispatch")
def dispatch(id: int):
    job = notifications.get(id)
    if job is None:
        return error(404, "Not found")
    entry = alumni[job["alumni_id"]]
    if job["status"] == "sent":
        return error(409, f'Notice already sent to {entry["email"]}')
    integrations.send_email(
        entry["email"],
        KINDS[job["kind"]],
        f'{entry["name"]}, class of {entry["class_year"]}, at {entry["employer"]}.',
    )
    job["status"] = "sent"
    deliveries.append({"notification_id": id, "service": "email"})
    log.info("Notice dispatched")
    return {"id": id, "status": "sent"}


@app.get("/my-data")
def my_data(x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return error(422, "Invalid input")
    jobs = [dict(job) for job in notifications.values() if job["owner_id"] == x_user_id]
    ids = {job["id"] for job in jobs}
    return {
        "user_id": x_user_id,
        "alumni": [dict(entry) for entry in alumni.values() if entry["owner_id"] == x_user_id],
        "notifications": jobs,
        "deliveries": [dict(item) for item in deliveries if item["notification_id"] in ids],
    }
