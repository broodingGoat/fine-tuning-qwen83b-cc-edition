import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")
_store = {"albums": {}, "choices": {}, "sequence": 0}
DISPLAY = ("id", "title", "family_name", "trip_geotag", "face_labels", "status")
TEXT = ("title", "family_name", "trip_geotag", "reminder_phone", "offer_email")


def failure(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def object_body(request):
    try:
        body = await request.json()
    except Exception:
        return None
    return body if type(body) is dict else None


def identity(request):
    value = request.headers.get("x-user-id")
    return value if value else None


def find_album(request, number):
    user = identity(request)
    if user is None:
        return None, failure(400, "missing caller")
    album = _store["albums"].get(number)
    if album is None or album["user"] != user:
        return None, failure(404, "album not found")
    return album, None


@app.post("/albums", status_code=201)
async def add(request: Request):
    user = identity(request)
    if user is None:
        return failure(400, "missing caller")
    body = await object_body(request)
    if body is None:
        return failure(400, "invalid album")
    if not all(type(body.get(field)) is str for field in TEXT):
        return failure(400, "invalid album")
    faces = body.get("face_labels")
    if type(faces) is not list or not all(type(face) is str for face in faces):
        return failure(400, "invalid album")
    state = body.get("status")
    if type(state) is not str:
        return failure(400, "invalid album")
    if state not in {"ready", "draft"}:
        return failure(422, "invalid status")
    _store["sequence"] += 1
    number = _store["sequence"]
    album = {field: body[field] for field in TEXT}
    album.update(
        id=number, user=user, face_labels=faces.copy(), status=state
    )
    _store["albums"][number] = album
    logger.info("created album")
    return {"id": number}


@app.get("/albums/{album_id}")
async def show(album_id: int, request: Request):
    album, problem = find_album(request, album_id)
    if problem is not None:
        return problem
    logger.info("displayed album")
    return {field: album[field] for field in DISPLAY}


@app.patch("/albums/{album_id}")
async def change(album_id: int, request: Request):
    album, problem = find_album(request, album_id)
    if problem is not None:
        return problem
    body = await object_body(request)
    if body is None or type(body.get("status")) is not str:
        return failure(400, "invalid update")
    if body["status"] not in {"draft", "ready"}:
        return failure(422, "invalid status")
    if album["status"] == "ready":
        return failure(409, "album is ready")
    album["status"] = body["status"]
    logger.info("changed album status")
    return {"id": album_id, "status": album["status"]}


@app.post("/albums/{album_id}/reminder")
async def send_reminder(album_id: int, request: Request):
    album, problem = find_album(request, album_id)
    if problem is not None:
        return problem
    if album["status"] == "draft":
        return failure(409, "album is not ready")
    integrations.send_sms(album["reminder_phone"], "Your album is ready.")
    logger.info("sent album reminder")
    return {"sent": True}


@app.put("/me/preferences")
async def choose(request: Request):
    user = identity(request)
    if user is None:
        return failure(400, "missing caller")
    body = await object_body(request)
    if body is None or type(body.get("partner_offers")) is not bool:
        return failure(400, "invalid preferences")
    _store["choices"][user] = body["partner_offers"]
    logger.info("changed offer choice")
    return {"partner_offers": body["partner_offers"]}


@app.get("/me/preferences")
async def choice(request: Request):
    user = identity(request)
    if user is None:
        return failure(400, "missing caller")
    logger.info("viewed offer choice")
    return {"partner_offers": _store["choices"].get(user, False)}


@app.post("/admin/print-offers")
async def dispatch(request: Request):
    body = await object_body(request)
    if body is None or type(body.get("album_id")) is not int:
        return failure(400, "invalid offer request")
    album = _store["albums"].get(body["album_id"])
    if album is None:
        return failure(404, "album not found")
    if _store["choices"].get(album["user"], False) is not True:
        logger.info("skipped offer")
        return {"sent": False}
    address = album["offer_email"]
    number = album["id"]
    integrations.send_email(
        address, "Photo print offer", "A photo print offer is available."
    )
    integrations.share_with_partner(
        "print_studio", dict(album_id=number, offer_email=address)
    )
    integrations.track("print_offer_sent", properties={"album_id": number})
    logger.info("dispatched offer")
    return {"sent": True}
