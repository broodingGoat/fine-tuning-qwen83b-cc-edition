import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
photos = {}
deliveries = []
next_id = 1
SUBJECT = "Album photo ready"
BODY = "A photo in your family album is ready."
FIELDS = ("photo_title", "geotag", "faces", "contact_email", "family_note")


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def identity(request):
    return request.headers.get("X-User-Id") or None


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeError):
        return None
    return body if isinstance(body, dict) else None


def owned(photo_id, owner):
    item = photos.get(photo_id)
    return item if item is not None and item["owner_id"] == owner else None


@app.post("/photos")
async def add_photo(request: Request):
    global next_id
    owner = identity(request)
    if owner is None:
        return error(400, "X-User-Id is required")
    body = await object_body(request)
    if body is None:
        return error(400, "Invalid JSON input")
    for field in FIELDS:
        if field not in body:
            return error(400, "Missing field")
    if any(not isinstance(body[field], str) for field in FIELDS if field != "faces"):
        return error(400, "Invalid field type")
    if not isinstance(body["faces"], list) or any(
        not isinstance(face, str) for face in body["faces"]
    ):
        return error(400, "Invalid field type")
    photo_id = next_id
    next_id += 1
    photos[photo_id] = {
        "id": photo_id,
        "owner_id": owner,
        **{field: body[field] for field in FIELDS},
        "status": "draft",
    }
    logger.info("photo created %s: %s", photo_id, photos[photo_id])
    return JSONResponse(status_code=201, content={"id": photo_id})


@app.patch("/photos/{photo_id}/status")
async def set_status(photo_id: int, request: Request):
    owner = identity(request)
    if owner is None:
        return error(400, "X-User-Id is required")
    body = await object_body(request)
    if body is None or not isinstance(body.get("status"), str):
        return error(400, "Invalid status input")
    if body["status"] not in ("ready", "archived"):
        return error(400, "status must be one of: ready, archived")
    photo = owned(photo_id, owner)
    if photo is None:
        return error(404, "Photo not found")
    if photo["status"] == "archived":
        return error(409, "Photo is archived")
    photo["status"] = body["status"]
    return {"id": photo_id, "status": photo["status"]}


@app.post("/photos/{photo_id}/notice")
async def send_notice(photo_id: int, request: Request):
    owner = identity(request)
    if owner is None:
        return error(400, "X-User-Id is required")
    body = await object_body(request)
    if body is None:
        return error(400, "Invalid JSON input")
    photo = owned(photo_id, owner)
    if photo is None:
        return error(404, "Photo not found")
    if photo["status"] != "ready":
        return error(409, "Photo is not ready")
    address = photo["contact_email"]
    integrations.send_email(address, SUBJECT, BODY)
    deliveries.append({
        "service": "email",
        "photo_id": photo_id,
        "to": address,
        "subject": SUBJECT,
        "body": BODY,
    })
    logger.info("photo notice sent %s", photo_id)
    return {"id": photo_id, "notice": "sent"}


@app.get("/my-data")
async def my_data(request: Request):
    owner = identity(request)
    if owner is None:
        return error(400, "X-User-Id is required")
    ids = {
        photo_id for photo_id, photo in photos.items()
        if photo["owner_id"] == owner
    }
    return {
        "photos": [
            photo.copy() for photo in photos.values()
            if photo["owner_id"] == owner
        ],
        "deliveries": [
            delivery.copy() for delivery in deliveries
            if delivery["photo_id"] in ids
        ],
    }
