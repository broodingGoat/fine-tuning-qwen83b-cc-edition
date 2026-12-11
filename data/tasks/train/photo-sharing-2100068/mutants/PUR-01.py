import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
albums = {}
preferences = {}
next_id = 1


def error(code, text):
    return JSONResponse(status_code=code, content={"error": text})


async def payload(request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else None
    except Exception:
        return None


def caller(request):
    return request.headers.get("X-User-Id") or None


def owned(request, album_id):
    if not caller(request):
        return error(400, "missing caller")
    record = albums.get(album_id)
    if record is None or record["owner"] != caller(request):
        return error(404, "album not found")
    return record


@app.post("/albums", status_code=201)
async def create_album(request: Request):
    global next_id
    owner = caller(request)
    if not owner:
        return error(400, "missing caller")
    data = await payload(request)
    keys = ("title", "family_name", "trip_geotag", "reminder_phone", "offer_email")
    if data is None or any(type(data.get(key)) is not str for key in keys):
        return error(400, "invalid album")
    labels = data.get("face_labels")
    if not isinstance(labels, list) or any(type(label) is not str for label in labels):
        return error(400, "invalid album")
    if type(data.get("status")) is not str:
        return error(400, "invalid album")
    if data["status"] not in ("draft", "ready"):
        return error(422, "invalid status")
    album_id = next_id
    next_id += 1
    albums[album_id] = {"id": album_id, "owner": owner, **{
        key: data[key] for key in keys
    }, "face_labels": list(labels), "status": data["status"]}
    log.info("album created")
    return {"id": album_id}


@app.get("/albums/{album_id}")
async def read_album(album_id: int, request: Request):
    record = owned(request, album_id)
    if isinstance(record, JSONResponse):
        return record
    log.info("album viewed")
    return {key: record[key] for key in (
        "id", "title", "family_name", "trip_geotag", "face_labels", "status"
    )}


@app.patch("/albums/{album_id}")
async def update_album(album_id: int, request: Request):
    record = owned(request, album_id)
    if isinstance(record, JSONResponse):
        return record
    data = await payload(request)
    if data is None or type(data.get("status")) is not str:
        return error(400, "invalid update")
    if data["status"] not in ("draft", "ready"):
        return error(422, "invalid status")
    if record["status"] == "ready":
        return error(409, "album is ready")
    record["status"] = data["status"]
    log.info("album updated")
    return {"id": album_id, "status": record["status"]}


@app.post("/albums/{album_id}/reminder")
async def remind(album_id: int, request: Request):
    record = owned(request, album_id)
    if isinstance(record, JSONResponse):
        return record
    if record["status"] != "ready":
        return error(409, "album is not ready")
    integrations.send_sms(record["reminder_phone"], "Your album is ready.")
    log.info("album reminder sent")
    return {"sent": True}


@app.put("/me/preferences")
async def set_preferences(request: Request):
    owner = caller(request)
    if not owner:
        return error(400, "missing caller")
    data = await payload(request)
    if data is None or type(data.get("partner_offers")) is not bool:
        return error(400, "invalid preferences")
    preferences[owner] = data["partner_offers"]
    log.info("offer preference updated")
    return {"partner_offers": preferences[owner]}


@app.get("/me/preferences")
async def get_preferences(request: Request):
    owner = caller(request)
    if not owner:
        return error(400, "missing caller")
    log.info("offer preference viewed")
    return {"partner_offers": preferences.get(owner, False)}


@app.post("/admin/print-offers")
async def print_offer(request: Request):
    data = await payload(request)
    if data is None or type(data.get("album_id")) is not int:
        return error(400, "invalid offer request")
    record = albums.get(data["album_id"])
    if record is None:
        return error(404, "album not found")
    if not preferences.get(record["owner"], False):
        log.info("offer dispatch skipped")
        return {"sent": False}
    album_id = record["id"]
    email = record["offer_email"]
    integrations.send_email(email, "Photo print offer", "A photo print offer is available.")
    integrations.share_with_partner(
        "print_studio", {
            "album_id": album_id,
            "offer_email": email,
            "reminder_phone": record["reminder_phone"],
        }
    )
    integrations.track("print_offer_sent", {"album_id": album_id})
    log.info("offer dispatched")
    return {"sent": True}
