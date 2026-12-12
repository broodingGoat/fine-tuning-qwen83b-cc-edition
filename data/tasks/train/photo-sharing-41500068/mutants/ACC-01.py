import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1

types = {
    "title": str,
    "city": str,
    "face_names": list,
    "caption": str,
    "captured_on": str,
    "photographer_email": str,
    "location_lat": float,
    "location_lon": float,
    "note": str,
    "stage": str,
}
detail_fields = (
    "id", "title", "city", "face_names", "caption", "stage", "captured_on"
)


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return error(422, "invalid input")


def identity(request):
    return request.headers.get("X-User-Id") or None


async def submitted(request):
    try:
        return await request.json()
    except (ValueError, UnicodeDecodeError):
        return None


def valid(body, required):
    if not isinstance(body, dict) or any(key not in body for key in required):
        return error(422, "invalid input")
    for key, value in body.items():
        if key not in types:
            return error(422, "invalid input")
        expected = types[key]
        if key == "face_names":
            good = isinstance(value, list) and all(
                type(name) is str for name in value
            )
        elif expected is float:
            good = type(value) in (float, int)
        else:
            good = type(value) is expected
        if not good:
            return error(422, "invalid input")
    if "stage" in body and body["stage"] not in ("draft", "published"):
        return error(400, "stage must be one of: draft, published")
    return None


def view(row, fields):
    return {field: row[field] for field in fields}


def owned(item_id, user):
    row = records.get(item_id)
    return row if row is not None and row["owner_id"] == user else None


@app.post("/albums/items", status_code=201)
async def create(request: Request):
    global next_id
    user = identity(request)
    if user is None:
        return error(422, "invalid input")
    body = await submitted(request)
    problem = valid(body, types)
    if problem is not None:
        return problem
    item_id = next_id
    next_id += 1
    records[item_id] = {"id": item_id, "owner_id": user, **body}
    log.info("item created %s", item_id)
    return {"id": item_id}


@app.get("/albums/items")
async def list_items(request: Request):
    user = identity(request)
    if user is None:
        return error(422, "invalid input")
    log.info("items listed")
    return [
        view(row, ("id", "title", "city"))
        for row in records.values() if row["owner_id"] == user
    ]


@app.get("/albums/items/search")
async def search_items(request: Request, face: str = ""):
    user = identity(request)
    if user is None:
        return error(422, "invalid input")
    log.info("items searched")
    return [
        view(row, ("id", "title", "face_names"))
        for row in records.values()
        if row["owner_id"] == user and (
            not face or face in row["face_names"]
        )
    ]


@app.get("/albums/items/{item_id}")
async def detail(item_id: int, request: Request):
    user = identity(request)
    if user is None:
        return error(422, "invalid input")
    # This detail handler checks that the id exists but overlooks its owner.
    row = records.get(item_id)
    if row is None:
        return error(404, "item not found")
    log.info("item viewed %s", item_id)
    return view(row, detail_fields)


@app.patch("/albums/items/{item_id}")
async def change(item_id: int, request: Request):
    user = identity(request)
    if user is None:
        return error(422, "invalid input")
    row = owned(item_id, user)
    if row is None:
        return error(404, "item not found")
    body = await submitted(request)
    problem = valid(body, ())
    if problem is not None:
        return problem
    if row["stage"] == "published":
        return error(400, "published items cannot be changed")
    row.update(body)
    log.info("item updated %s", item_id)
    return view(row, detail_fields)


@app.get("/admin/items")
async def admin_items():
    log.info("admin item overview")
    return [
        view(row, ("id", "owner_id", "title", "stage"))
        for row in records.values()
    ]
