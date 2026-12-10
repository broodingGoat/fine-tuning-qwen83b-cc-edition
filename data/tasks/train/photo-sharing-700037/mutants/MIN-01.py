import copy
import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")
albums = {}
exports = {}


class Photo(BaseModel):
    file_name: str
    person_names: list[str]
    geotag: str
    face_labels: list[str]


class AlbumInput(BaseModel):
    owner_id: str
    title: str
    photos: list[Photo]


class ExportInput(BaseModel):
    delivery_email: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=400, content={"detail": "Invalid request"})


@app.exception_handler(Exception)
async def unexpected(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


def owner_for(album_id, user_id):
    entry = albums.get(album_id)
    if entry is None or not user_id or entry["owner_id"] != user_id:
        raise HTTPException(404, "Not found")
    return entry


@app.post("/admin/albums")
def create_album(data: AlbumInput):
    album_id = len(albums) + 1
    albums[album_id] = {
        "owner_id": data.owner_id,
        "title": data.title,
        "photos": [p.model_dump() for p in data.photos],
    }
    log.info("album created id=%s", album_id)
    return {"album_id": album_id}


@app.get("/albums/{album_id}/preview")
def preview(album_id: int, x_user_id: str | None = Header(default=None)):
    entry = owner_for(album_id, x_user_id)
    return {
        "album_id": album_id,
        "title": entry["title"],
        "photo_count": len(entry["photos"]),
        "photos": entry["photos"],
    }


@app.post("/albums/{album_id}/exports")
def create_export(
    album_id: int, data: ExportInput, x_user_id: str | None = Header(default=None)
):
    entry = owner_for(album_id, x_user_id)
    export_id = len(exports) + 1
    exports[export_id] = {
        "owner_id": x_user_id,
        "album_id": album_id,
        "status": "ready",
        "delivery_email": data.delivery_email,
        "photos": copy.deepcopy(entry["photos"]),
    }
    integrations.send_email(
        data.delivery_email, "Album export ready", f"Export {export_id} is ready."
    )
    integrations.track(
        "album_export_created",
        {"album_id": album_id, "photo_count": len(entry["photos"])},
    )
    log.info("export created id=%s", export_id)
    return {"export_id": export_id, "status": "ready"}


@app.get("/exports/{export_id}")
def get_export(export_id: int, x_user_id: str | None = Header(default=None)):
    entry = exports.get(export_id)
    if entry is None or not x_user_id or entry["owner_id"] != x_user_id:
        raise HTTPException(404, "Not found")
    return {
        "export_id": export_id,
        "album_id": entry["album_id"],
        "status": entry["status"],
        "photos": entry["photos"],
    }


@app.get("/my-data")
def my_data(x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        raise HTTPException(404, "Not found")
    own_albums = [
        {"album_id": key, "title": value["title"], "photos": value["photos"]}
        for key, value in albums.items()
        if value["owner_id"] == x_user_id
    ]
    own_exports = [
        {
            "export_id": key,
            "album_id": value["album_id"],
            "status": value["status"],
            "delivery_email": value["delivery_email"],
            "photos": value["photos"],
        }
        for key, value in exports.items()
        if value["owner_id"] == x_user_id
    ]
    sent_to = [
        {"service": service, "export_id": item["export_id"]}
        for item in own_exports
        for service in ("email", "analytics")
    ]
    return {
        "user_id": x_user_id,
        "albums": own_albums,
        "exports": own_exports,
        "sent_to": sent_to,
    }
