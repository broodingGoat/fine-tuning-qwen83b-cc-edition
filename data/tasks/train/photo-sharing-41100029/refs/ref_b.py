import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
audit = logging.getLogger("app")
SUBJECT = "Album photo ready"
BODY = "A photo in your family album is ready."


class Album:
    def __init__(self):
        self.entries = []
        self.sent = []

    def find(self, number, user):
        for entry in self.entries:
            if entry["id"] == number and entry["owner_id"] == user:
                return entry
        return None

    def add(self, user, data):
        number = len(self.entries) + 1
        entry = dict(id=number, owner_id=user, status="draft")
        entry.update(data)
        self.entries.append(entry)
        return number


album = Album()


def fail(status, text):
    return JSONResponse({"error": text}, status_code=status)


def caller(req):
    return req.headers.get("X-User-Id") or None


async def input_object(req):
    try:
        value = await req.json()
        if isinstance(value, dict):
            return value
    except (ValueError, UnicodeError):
        pass
    return None


def photo_fields(data):
    names = ("photo_title", "geotag", "contact_email", "family_note")
    if any(name not in data or type(data[name]) is not str for name in names):
        return None
    faces = data.get("faces")
    if type(faces) is not list or any(type(face) is not str for face in faces):
        return None
    return {key: data[key] for key in (*names, "faces")}


@app.post("/photos")
async def create(req: Request):
    user = caller(req)
    if user is None:
        return fail(400, "X-User-Id is required")
    data = await input_object(req)
    fields = photo_fields(data) if data is not None else None
    if fields is None:
        return fail(400, "Invalid photo input")
    number = album.add(user, fields)
    audit.info("photo created %s", number)
    return JSONResponse({"id": number}, status_code=201)


@app.patch("/photos/{id}/status")
async def change(id: int, req: Request):
    user = caller(req)
    if user is None:
        return fail(400, "X-User-Id is required")
    data = await input_object(req)
    if data is None or type(data.get("status")) is not str:
        return fail(400, "Invalid status input")
    target = data["status"]
    if target not in ("ready", "archived"):
        return fail(400, "status must be one of: ready, archived")
    entry = album.find(id, user)
    if entry is None:
        return fail(404, "Photo not found")
    if entry["status"] == "archived":
        return fail(409, "Photo is archived")
    entry["status"] = target
    return {"id": id, "status": target}


@app.post("/photos/{id}/notice")
async def notice(id: int, req: Request):
    user = caller(req)
    if user is None:
        return fail(400, "X-User-Id is required")
    if await input_object(req) is None:
        return fail(400, "Invalid JSON input")
    entry = album.find(id, user)
    if entry is None:
        return fail(404, "Photo not found")
    if entry["status"] != "ready":
        return fail(409, "Photo is not ready")
    to = entry["contact_email"]
    integrations.send_email(to, SUBJECT, BODY)
    album.sent.append(dict(
        service="email", photo_id=id, to=to, subject=SUBJECT, body=BODY
    ))
    audit.info("photo notice sent %s", id)
    return {"id": id, "notice": "sent"}


@app.get("/my-data")
async def inventory(req: Request):
    user = caller(req)
    if user is None:
        return fail(400, "X-User-Id is required")
    entries = [
        entry.copy() for entry in album.entries
        if entry["owner_id"] == user
    ]
    numbers = {entry["id"] for entry in entries}
    sent = [
        item.copy() for item in album.sent
        if item["photo_id"] in numbers
    ]
    return {"photos": entries, "deliveries": sent}
