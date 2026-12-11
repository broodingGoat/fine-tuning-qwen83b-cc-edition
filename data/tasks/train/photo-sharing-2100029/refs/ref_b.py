import logging
from itertools import count

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
events = logging.getLogger("app")
album = {}
identifiers = count(1)


def fail(code, reason):
    return JSONResponse({"error": reason}, status_code=code)


async def parse(request):
    try:
        body = await request.json()
        return body if type(body) is dict else None
    except (ValueError, UnicodeDecodeError):
        return None


def check(body, fields, faces=False):
    if body is None or any(type(body.get(field)) is not str for field in fields):
        return False
    if faces:
        names = body.get("face_names")
        if type(names) is not list or any(type(name) is not str for name in names):
            return False
    return True


def owned(ident, caller):
    item = album.get(ident)
    return item if caller and item is not None and item["owner"] == caller else None


def display(item):
    return dict(
        id=item["id"],
        title=item["title"],
        geotag=item["geotag"],
        face_names=item["face_names"][:],
        visibility=item["visibility"],
        state=item["state"],
    )


@app.post("/photos")
async def create(request: Request, x_user_id: str | None = Header(None)):
    body = await parse(request)
    if not x_user_id or not check(
        body, ("title", "geotag", "captured_on", "notification_email", "visibility"), True
    ):
        return fail(422, "invalid input")
    if body["visibility"] not in {"family", "album_only"}:
        return fail(422, "invalid visibility")
    ident = next(identifiers)
    album[ident] = dict(
        id=ident,
        owner=x_user_id,
        title=body["title"],
        geotag=body["geotag"],
        face_names=body["face_names"][:],
        captured_on=body["captured_on"],
        notification_email=body["notification_email"],
        visibility=body["visibility"],
        state="draft",
    )
    events.info("created photo %d", ident)
    integrations.send_email(body["notification_email"], "Photo saved", f"Photo {ident} saved")
    integrations.track("photo_created", {"photo_id": ident})
    return {"id": ident}


@app.get("/photos/{photo_id}")
async def read(photo_id: int, x_user_id: str | None = Header(None)):
    item = owned(photo_id, x_user_id)
    if item is None:
        return fail(404, "photo not found")
    events.info("viewed photo %d", photo_id)
    return display(item)


@app.patch("/photos/{photo_id}")
async def revise(photo_id: int, request: Request, x_user_id: str | None = Header(None)):
    item = owned(photo_id, x_user_id)
    if item is None:
        return fail(404, "photo not found")
    body = await parse(request)
    if not check(body, ("title", "geotag"), True):
        return fail(422, "invalid input")
    if item["state"] != "draft":
        return fail(409, "photo already published")
    item.update(
        title=body["title"],
        geotag=body["geotag"],
        face_names=body["face_names"][:],
    )
    events.info("edited photo %d", photo_id)
    return display(item)


@app.post("/photos/{photo_id}/publish")
async def publish(photo_id: int, request: Request, x_user_id: str | None = Header(None)):
    item = owned(photo_id, x_user_id)
    if item is None:
        return fail(404, "photo not found")
    if await parse(request) is None:
        return fail(422, "invalid input")
    if item["state"] != "draft":
        return fail(409, "photo already published")
    item["state"] = "published"
    events.info("published photo %d", photo_id)
    return {"id": photo_id, "state": item["state"]}
