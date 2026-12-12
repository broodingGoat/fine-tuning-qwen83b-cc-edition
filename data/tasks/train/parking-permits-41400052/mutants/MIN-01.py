import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
permits = {}
next_id = 1
FIELDS = ("name", "plate_number", "street", "city", "contact_email",
          "contact_phone", "resident_note", "permit_zone", "status")
DETAIL = ("id", "name", "plate_number", "street", "city", "permit_zone", "status")


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"error": "invalid input"}, status_code=422)


def fail(code, message):
    raise HTTPException(code, message)


async def body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        fail(422, "invalid input")
    if not isinstance(value, dict):
        fail(422, "invalid input")
    return value


def check(value, names, required=True):
    if (not isinstance(value, dict)
            or (required and any(key not in value for key in names))
            or any(key not in names or type(item) is not str
                   for key, item in value.items())):
        fail(422, "invalid input")
    if value.get("status") not in (None, "active", "paused"):
        fail(400, "status must be one of: active, paused")
    return value


def owner(header):
    if not header:
        fail(422, "invalid input")
    return header


def get(permit_id, user):
    record = permits.get(permit_id)
    if record is None or record["_owner"] != owner(user):
        fail(404, "permit not found")
    return record


def view(record, keys):
    return {key: record[key] for key in keys}


@app.post("/permits")
async def create(request: Request, x_user_id: str | None = Header(None)):
    global next_id
    user = owner(x_user_id)
    incoming = check(await body(request), FIELDS)
    record = dict(incoming)
    record.update(id=next_id, _owner=user)
    permits[next_id] = record
    next_id += 1
    log.info("permit created")
    return {"id": record["id"]}


@app.get("/permits")
def list_permits(x_user_id: str | None = Header(None)):
    user = owner(x_user_id)
    log.info("permits listed")
    return {"permits": [view(p, ("id", "plate_number", "permit_zone"))
                        for p in permits.values() if p["_owner"] == user]}


@app.post("/permits/search")
async def search(request: Request, x_user_id: str | None = Header(None)):
    user = owner(x_user_id)
    query = check(await body(request), ("plate_number",))
    log.info("permits searched")
    return {"permits": [view(p, ("id", "plate_number", "street"))
                        for p in permits.values()
                        if p["_owner"] == user and p["plate_number"] == query["plate_number"]]}


@app.get("/permits/{permit_id}")
def detail(permit_id: int, x_user_id: str | None = Header(None)):
    result = view(get(permit_id, x_user_id), DETAIL)
    log.info("permit viewed")
    return result


@app.patch("/permits/{permit_id}")
async def change(permit_id: int, request: Request, x_user_id: str | None = Header(None)):
    record = get(permit_id, x_user_id)
    incoming = check(await body(request), FIELDS, required=False)
    if record["status"] == "paused":
        fail(409, "permit is paused")
    record.update(incoming)
    log.info("permit changed")
    return view(record, DETAIL)


@app.post("/admin/permits/export")
async def export(request: Request):
    query = check(await body(request), ("permit_zone",))
    matching = [p for p in permits.values()
                if p["permit_zone"] == query["permit_zone"]]
    records = [view(p, ("id", "name", "plate_number", "street", "permit_zone"))
               for p in matching]
    log.info("permit export prepared")
    return {
        "count": len(records),
        "permits": records,
        "export_contact_email": matching[0]["contact_email"] if matching else None,
    }
