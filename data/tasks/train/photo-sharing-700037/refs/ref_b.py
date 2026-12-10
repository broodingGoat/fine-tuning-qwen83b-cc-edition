import copy
import itertools
import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from integrations import send_email, track

app = FastAPI()
logger = logging.getLogger("app")
numbers = itertools.count(1)
export_numbers = itertools.count(1)
album_rows = []
export_rows = []
destinations = []


class Picture(BaseModel):
    file_name: str
    person_names: list[str]
    geotag: str
    face_labels: list[str]


class AlbumRequest(BaseModel):
    owner_id: str
    title: str
    photos: list[Picture]


class DeliveryRequest(BaseModel):
    delivery_email: str


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, error: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=400)


@app.exception_handler(Exception)
async def server_error(request: Request, error: Exception):
    return JSONResponse({"detail": "Request failed"}, status_code=500)


def find_row(rows, identifier, user):
    if not user:
        raise HTTPException(404, "Not found")
    for row in rows:
        if row["id"] == identifier and row["owner"] == user:
            return row
    raise HTTPException(404, "Not found")


@app.post("/admin/albums")
def add_album(payload: AlbumRequest):
    key = next(numbers)
    album_rows.append({
        "id": key,
        "owner": payload.owner_id,
        "title": payload.title,
        "photos": [picture.model_dump() for picture in payload.photos],
    })
    logger.info("created album %d", key)
    return {"album_id": key}


@app.get("/albums/{album_id}/preview")
def album_preview(album_id: int, x_user_id: str | None = Header(None)):
    row = find_row(album_rows, album_id, x_user_id)
    return {
        "album_id": row["id"],
        "title": row["title"],
        "photo_count": len(row["photos"]),
    }


@app.post("/albums/{album_id}/exports")
def start_export(
    album_id: int, payload: DeliveryRequest, x_user_id: str | None = Header(None)
):
    album = find_row(album_rows, album_id, x_user_id)
    key = next(export_numbers)
    export_rows.append({
        "id": key,
        "owner": x_user_id,
        "album_id": album_id,
        "email": payload.delivery_email,
        "photos": copy.deepcopy(album["photos"]),
    })
    send_email(payload.delivery_email, "Album export ready", f"Export {key} is ready.")
    destinations.extend([(key, "email"), (key, "analytics")])
    track("album_export_created", {
        "album_id": album_id,
        "photo_count": len(album["photos"]),
    })
    logger.info("created export %d", key)
    return {"export_id": key, "status": "ready"}


@app.get("/exports/{export_id}")
def export_result(export_id: int, x_user_id: str | None = Header(None)):
    row = find_row(export_rows, export_id, x_user_id)
    return {
        "export_id": row["id"],
        "album_id": row["album_id"],
        "status": "ready",
        "photos": row["photos"],
    }


@app.get("/my-data")
def held_data(x_user_id: str | None = Header(None)):
    if not x_user_id:
        raise HTTPException(404, "Not found")
    selected_albums = [row for row in album_rows if row["owner"] == x_user_id]
    selected_exports = [row for row in export_rows if row["owner"] == x_user_id]
    own_ids = {row["id"] for row in selected_exports}
    return {
        "user_id": x_user_id,
        "albums": [
            {"album_id": row["id"], "title": row["title"], "photos": row["photos"]}
            for row in selected_albums
        ],
        "exports": [
            {
                "export_id": row["id"],
                "album_id": row["album_id"],
                "status": "ready",
                "delivery_email": row["email"],
                "photos": row["photos"],
            }
            for row in selected_exports
        ],
        "sent_to": [
            {"service": service, "export_id": key}
            for key, service in destinations
            if key in own_ids
        ],
    }
