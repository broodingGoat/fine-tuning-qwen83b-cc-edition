import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
records = []
FIELDS = ("name", "old_address", "new_address", "phone", "contact_email",
          "move_date", "move_notes", "move_size")
DETAIL_KEYS = ("id", "name", "old_address", "new_address", "phone", "move_size", "status")


@app.exception_handler(HTTPException)
async def handle_error(request, exception):
    return JSONResponse({"error": str(exception.detail)}, status_code=exception.status_code)


def fail(status, message):
    raise HTTPException(status_code=status, detail=message)


def identity(header):
    if header is None or header == "":
        fail(422, "missing user")
    return header


def find(number, header):
    caller = identity(header)
    for record in records:
        if record["id"] == number and record["_user"] == caller:
            return record
    fail(404, "quote not found")


def projection(record, names):
    return {name: record[name] for name in names}


async def json_object(request):
    try:
        value = await request.json()
    except Exception:
        fail(422, "invalid JSON")
    if not isinstance(value, dict):
        fail(422, "invalid JSON")
    return value


def check(value, keys, mandatory=()):
    if any(key not in value for key in mandatory):
        fail(422, "invalid fields")
    for key, entry in value.items():
        if key not in keys or not isinstance(entry, str):
            fail(422, "invalid fields")
    if value.get("move_size", "small") not in ("small", "medium", "large"):
        fail(422, "invalid move_size")
    if value.get("status", "draft") not in ("draft", "confirmed"):
        fail(422, "invalid status")


@app.post("/quotes")
async def new_quote(request: Request, x_user_id: str | None = Header(None)):
    caller = identity(x_user_id)
    values = await json_object(request)
    check(values, FIELDS, FIELDS)
    number = len(records) + 1
    records.append(dict(values, id=number, _user=caller, status="draft"))
    logger.info("created quote %d", number)
    return {"id": number}


@app.get("/quotes")
def all_quotes(x_user_id: str | None = Header(None)):
    caller = identity(x_user_id)
    logger.info("listed quotes")
    return {"quotes": [projection(r, ("id", "name", "new_address", "move_size"))
                       for r in records if r["_user"] == caller]}


@app.get("/quotes/search")
def matching_quotes(q: str | None = None, x_user_id: str | None = Header(None)):
    caller = identity(x_user_id)
    if q is None:
        fail(422, "missing query")
    logger.info("searched quotes")
    return {"quotes": [projection(r, ("id", "name", "old_address"))
                       for r in records if r["_user"] == caller
                       and q.casefold() in r["new_address"].casefold()]}


@app.get("/quotes/{quote_id}")
def get_quote(quote_id: int, x_user_id: str | None = Header(None)):
    r = find(quote_id, x_user_id)
    logger.info("viewed quote %d", quote_id)
    return projection(r, DETAIL_KEYS)


@app.patch("/quotes/{quote_id}")
async def edit_quote(quote_id: int, request: Request,
                     x_user_id: str | None = Header(None)):
    r = find(quote_id, x_user_id)
    values = await json_object(request)
    check(values, (*FIELDS, "status"))
    if r["status"] == "confirmed":
        fail(400, "quote is confirmed")
    r.update(values)
    logger.info("edited quote %d", quote_id)
    return projection(r, DETAIL_KEYS)


@app.get("/quotes/{quote_id}/schedule")
def schedule_quote(quote_id: int, x_user_id: str | None = Header(None)):
    r = find(quote_id, x_user_id)
    logger.info("viewed schedule %d", quote_id)
    return projection(r, ("id", "name", "new_address", "move_date"))


@app.post("/quotes/{quote_id}/dispatch")
async def dispatch_quote(quote_id: int, request: Request,
                         x_user_id: str | None = Header(None)):
    r = find(quote_id, x_user_id)
    values = await json_object(request)
    if values:
        fail(422, "invalid fields")
    outgoing = projection(r, ("name", "old_address", "new_address", "move_date"))
    outgoing["quote_id"] = quote_id
    integrations.share_with_partner("moving_dispatch", outgoing)
    logger.info("dispatched quote %d", quote_id)
    return {"id": quote_id, "dispatched": True}
