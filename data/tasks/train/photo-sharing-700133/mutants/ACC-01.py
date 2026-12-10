import itertools
import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


app = FastAPI()
logger = logging.getLogger("app")
photos = {}
numbers = itertools.count(1)

CREATE_FIELDS = (
    "photo_title",
    "geotag",
    "face_names",
    "family_notes",
    "contributor_email",
    "event_contact_phone",
    "event_date",
)
EDIT_FIELDS = ("photo_title", "geotag", "face_names")


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=400, content={"detail": "Invalid photo input"})


def user_from(request):
    user = request.headers.get("X-User-Id")
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


async def input_fields(request, fields):
    try:
        incoming = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Invalid photo input")
    if not isinstance(incoming, dict) or any(key not in incoming for key in fields):
        raise HTTPException(status_code=400, detail="Invalid photo input")
    selected = {key: incoming[key] for key in fields}
    for key, value in selected.items():
        if key == "face_names":
            if not isinstance(value, list) or any(
                not isinstance(name, str) for name in value
            ):
                raise HTTPException(status_code=400, detail="Invalid photo input")
        elif not isinstance(value, str):
            raise HTTPException(status_code=400, detail="Invalid photo input")
    if not selected["photo_title"].strip():
        raise HTTPException(status_code=400, detail="Invalid photo input")
    return selected


def owned(photo_id, user):
    record = photos.get(photo_id)
    if record is None or record["owner"] != user:
        raise HTTPException(status_code=404, detail="Photo not found")
    return record


def gallery(photo_id, record):
    return {
        "photo_id": photo_id,
        "photo_title": record["photo_title"],
        "geotag": record["geotag"],
        "face_names": list(record["face_names"]),
    }


@app.post("/photos")
async def add_photo(request: Request):
    user = user_from(request)
    fields = await input_fields(request, CREATE_FIELDS)
    photo_id = next(numbers)
    photos[photo_id] = {"owner": user, **fields}
    logger.info("photo_created")
    return {"photo_id": photo_id, "photo_title": fields["photo_title"]}


@app.get("/photos/{photo_id}")
async def view_photo(photo_id: int, request: Request):
    record = owned(photo_id, user_from(request))
    logger.info("photo_viewed")
    return gallery(photo_id, record)


@app.patch("/photos/{photo_id}")
async def edit_photo(photo_id: int, request: Request):
    user_from(request)
    changes = await input_fields(request, EDIT_FIELDS)
    # The edit path checks existence but overlooks ownership.
    record = photos.get(photo_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Photo not found")
    record.update(changes)
    logger.info("photo_updated")
    return gallery(photo_id, record)
