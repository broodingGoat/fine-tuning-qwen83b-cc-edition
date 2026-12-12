import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictStr, ValidationError

app = FastAPI()
logger = logging.getLogger("app")
store = {}
sequence = 0


def fail(code, message):
    return JSONResponse({"error": message}, status_code=code)


@app.exception_handler(RequestValidationError)
async def bad_path(request, exc):
    return fail(422, "invalid input")


class Edits(BaseModel):
    title: StrictStr | None = None
    city: StrictStr | None = None
    face_names: list[StrictStr] | None = None
    caption: StrictStr | None = None
    captured_on: StrictStr | None = None
    photographer_email: StrictStr | None = None
    location_lat: float | None = None
    location_lon: float | None = None
    note: StrictStr | None = None
    stage: StrictStr | None = None

    class Config:
        extra = "forbid"


class NewItem(BaseModel):
    title: StrictStr
    city: StrictStr
    face_names: list[StrictStr]
    caption: StrictStr
    captured_on: StrictStr
    photographer_email: StrictStr
    location_lat: float
    location_lon: float
    note: StrictStr
    stage: StrictStr

    class Config:
        extra = "forbid"


async def parse(request, model):
    try:
        raw = await request.json()
        parsed = model.parse_obj(raw).dict(exclude_unset=True)
        if any(value is None for value in parsed.values()):
            return None
        return parsed
    except (ValueError, ValidationError, UnicodeDecodeError):
        return None


def caller(request):
    return request.headers.get("X-User-Id") or None


def pick(item, names):
    return {name: item[name] for name in names}


DETAIL = ("id", "title", "city", "face_names", "caption", "stage", "captured_on")


def find(item_id, user):
    item = store.get(item_id)
    return item if item is not None and item["owner_id"] == user else None


@app.post("/albums/items", status_code=201)
async def add(request: Request):
    global sequence
    user = caller(request)
    if user is None:
        return fail(422, "invalid input")
    fields = await parse(request, NewItem)
    if fields is None:
        return fail(422, "invalid input")
    if fields["stage"] not in ("draft", "published"):
        return fail(400, "stage must be one of: draft, published")
    sequence += 1
    store[sequence] = dict(fields, id=sequence, owner_id=user)
    logger.info("created item %s", sequence)
    return {"id": sequence}


@app.get("/albums/items")
async def index(request: Request):
    user = caller(request)
    if user is None:
        return fail(422, "invalid input")
    logger.info("listed album items")
    return [
        pick(item, ("id", "title", "city"))
        for item in store.values() if item["owner_id"] == user
    ]


@app.get("/albums/items/search")
async def by_face(request: Request, face: str = ""):
    user = caller(request)
    if user is None:
        return fail(422, "invalid input")
    logger.info("searched album items")
    return [
        pick(item, ("id", "title", "face_names"))
        for item in store.values()
        if item["owner_id"] == user and (
            not face or face in item["face_names"]
        )
    ]


@app.get("/albums/items/{item_id}")
async def show(item_id: int, request: Request):
    user = caller(request)
    if user is None:
        return fail(422, "invalid input")
    item = find(item_id, user)
    if item is None:
        return fail(404, "item not found")
    logger.info("viewed item %s", item_id)
    return pick(item, DETAIL)


@app.patch("/albums/items/{item_id}")
async def edit(item_id: int, request: Request):
    user = caller(request)
    if user is None:
        return fail(422, "invalid input")
    item = find(item_id, user)
    if item is None:
        return fail(404, "item not found")
    fields = await parse(request, Edits)
    if fields is None:
        return fail(422, "invalid input")
    if "stage" in fields and fields["stage"] not in ("draft", "published"):
        return fail(400, "stage must be one of: draft, published")
    if item["stage"] == "published":
        return fail(400, "published items cannot be changed")
    item.update(fields)
    logger.info("updated item %s", item_id)
    return pick(item, DETAIL)


@app.get("/admin/items")
async def overview():
    logger.info("listed admin items")
    return [
        pick(item, ("id", "owner_id", "title", "stage"))
        for item in store.values()
    ]
