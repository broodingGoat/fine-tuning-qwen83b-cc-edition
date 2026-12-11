import logging

from fastapi import Body, FastAPI, Header
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
entries = {}
jobs = {}
sent_to = []
counters = {"entry": 0, "job": 0}
subjects = {"alumni_update": "Alumni update", "reunion_news": "Reunion news"}


def problem(status, text):
    return JSONResponse({"error": text}, status_code=status)


def valid(value, requirements):
    return isinstance(value, dict) and all(
        key in value and type(value[key]) is kind
        for key, kind in requirements
    )


def allocate(which):
    counters[which] += 1
    return counters[which]


def owned(store, ident, user):
    item = store.get(ident)
    return item if item is not None and user and item["owner_id"] == user else None


def display_entry(item):
    return {
        "id": item["id"], "name": item["name"],
        "class_year": item["class_year"], "employer": item["employer"],
        "email": item["email"],
    }


def display_job(item):
    return {
        "id": item["id"], "alumni_id": item["alumni_id"],
        "kind": item["kind"], "status": item["status"],
    }


@app.post("/alumni")
def create_entry(
    body: object = Body(None),
    x_user_id: str | None = Header(None),
):
    if not x_user_id or not valid(
        body, [("name", str), ("class_year", int), ("employer", str), ("email", str)]
    ):
        return problem(422, "Invalid input")
    ident = allocate("entry")
    entries[ident] = dict(
        id=ident, owner_id=x_user_id, name=body["name"],
        class_year=body["class_year"], employer=body["employer"],
        email=body["email"],
    )
    logger.info("Directory entry created")
    return JSONResponse({"id": ident}, status_code=201)


@app.get("/alumni/{id}")
def read_entry(id: int, x_user_id: str | None = Header(None)):
    item = owned(entries, id, x_user_id)
    return display_entry(item) if item else problem(404, "Not found")


@app.patch("/alumni/{id}")
def revise_entry(
    id: int,
    body: object = Body(None),
    x_user_id: str | None = Header(None),
):
    item = owned(entries, id, x_user_id)
    if item is None:
        return problem(404, "Not found")
    if not valid(body, [("employer", str)]):
        return problem(422, "Invalid input")
    item["employer"] = body["employer"]
    logger.info("Directory entry revised")
    return display_entry(item)


@app.post("/notifications")
def queue_job(
    body: object = Body(None),
    x_user_id: str | None = Header(None),
):
    if not x_user_id or not valid(body, [("alumni_id", int), ("kind", str)]):
        return problem(422, "Invalid input")
    if body["kind"] not in subjects:
        return problem(400, "kind must be one of: alumni_update, reunion_news")
    entry = owned(entries, body["alumni_id"], x_user_id)
    if entry is None:
        return problem(404, "Not found")
    ident = allocate("job")
    jobs[ident] = dict(
        id=ident, owner_id=x_user_id, alumni_id=entry["id"],
        kind=body["kind"], status="queued",
    )
    logger.info("Notification job queued")
    return JSONResponse({"id": ident}, status_code=201)


@app.get("/notifications/{id}")
def read_job(id: int, x_user_id: str | None = Header(None)):
    item = owned(jobs, id, x_user_id)
    return display_job(item) if item else problem(404, "Not found")


@app.post("/admin/notifications/{id}/dispatch")
def send_job(id: int):
    job = jobs.get(id)
    if job is None:
        return problem(404, "Not found")
    if job["status"] != "queued":
        return problem(409, "Notice already sent")
    entry = entries[job["alumni_id"]]
    message = "{}, class of {}, at {}.".format(
        entry["name"], entry["class_year"], entry["employer"]
    )
    integrations.send_email(entry["email"], subjects[job["kind"]], message)
    job["status"] = "sent"
    sent_to.append((id, "email"))
    logger.info("Notification job dispatched")
    return {"id": id, "status": job["status"]}


@app.get("/my-data")
def inventory(x_user_id: str | None = Header(None)):
    if not x_user_id:
        return problem(422, "Invalid input")
    mine = [dict(job) for job in jobs.values() if job["owner_id"] == x_user_id]
    mine_ids = {job["id"] for job in mine}
    return {
        "user_id": x_user_id,
        "alumni": [dict(item) for item in entries.values() if item["owner_id"] == x_user_id],
        "notifications": mine,
        "deliveries": [
            {"notification_id": ident, "service": service}
            for ident, service in sent_to if ident in mine_ids
        ],
    }
