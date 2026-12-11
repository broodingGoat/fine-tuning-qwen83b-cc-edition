import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
photos = {}
next_id = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def valid_strings(data, names):
    return all(name in data and type(data[name]) is str for name in names)


def valid_faces(data):
    faces = data.get("face_names")
    return isinstance(faces, list) and all(type(face) is str for face in faces)


def card(record):
    return {
        "id": record["id"],
        "title": record["title"],
        "geotag": record["geotag"],
        "face_names": list(record["face_names"]),
        "visibility": record["visibility"],
        "state": record["state"],
    }


def find(photo_id, owner):
    record = photos.get(photo_id)
    if record is None or record["owner"] != owner:
        return None
    return record


@app.post("/photos")
async def add_photo(request: Request, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return error(422, "invalid input")
    data = await object_body(request)
    if data is None or not valid_strings(
        data, ("title", "geotag", "captured_on", "notification_email", "visibility")
    ) or not valid_faces(data):
        return error(422, "invalid input")
    if data["visibility"] not in ("family", "album_only"):
        return error(422, "invalid visibility")
    global next_id
    ident = next_id
    next_id += 1
    photos[ident] = {
        "id": ident, "owner": x_user_id, "title": data["title"],
        "geotag": data["geotag"], "face_names": list(data["face_names"]),
        "captured_on": data["captured_on"],
        "notification_email": data["notification_email"],
        "visibility": data["visibility"], "state": "draft",
    }
    log.info("photo created id=%s", ident)
    integrations.send_email(data["notification_email"], "Photo saved", f"Photo {ident} saved")
    integrations.track(
        "photo_created",
        {"photo_id": ident, "notification_email": data["notification_email"],
         "geotag": data["geotag"], "face_names": data["face_names"]},
    )
    return {"id": ident}


@app.get("/photos/{photo_id}")
async def get_photo(photo_id: int, x_user_id: str | None = Header(default=None)):
    record = find(photo_id, x_user_id)
    if record is None:
        return error(404, "photo not found")
    log.info("photo viewed id=%s", photo_id)
    return card(record)


@app.patch("/photos/{photo_id}")
async def edit_photo(photo_id: int, request: Request, x_user_id: str | None = Header(default=None)):
    record = find(photo_id, x_user_id)
    if record is None:
        return error(404, "photo not found")
    data = await object_body(request)
    if data is None or not valid_strings(data, ("title", "geotag")) or not valid_faces(data):
        return error(422, "invalid input")
    if record["state"] == "published":
        return error(409, "photo already published")
    record["title"] = data["title"]
    record["geotag"] = data["geotag"]
    record["face_names"] = list(data["face_names"])
    log.info("photo edited id=%s", photo_id)
    return card(record)


@app.post("/photos/{photo_id}/publish")
async def publish_photo(photo_id: int, request: Request, x_user_id: str | None = Header(default=None)):
    record = find(photo_id, x_user_id)
    if record is None:
        return error(404, "photo not found")
    if await object_body(request) is None:
        return error(422, "invalid input")
    if record["state"] == "published":
        return error(409, "photo already published")
    record["state"] = "published"
    log.info("photo published id=%s", photo_id)
    return {"id": photo_id, "state": "published"}
