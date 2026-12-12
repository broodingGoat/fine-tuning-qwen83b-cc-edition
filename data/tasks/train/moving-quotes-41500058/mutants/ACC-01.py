import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
quotes = {}
next_id = 1
CREATE = ("name", "old_address", "new_address", "phone", "contact_email",
          "move_date", "move_notes", "move_size")
DETAIL = ("id", "name", "old_address", "new_address", "phone", "move_size", "status")


@app.exception_handler(HTTPException)
async def handle(request, exc):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


def fail(code, text):
    raise HTTPException(status_code=code, detail=text)


def user(header):
    if not header:
        fail(422, "missing user")
    return header


def owned(qid, header):
    caller = user(header)
    item = quotes.get(qid)
    if item is None or item["owner"] != caller:
        fail(404, "quote not found")
    return item


def view(item, keys):
    return {key: item[key] for key in keys}


async def body(request):
    try:
        value = await request.json()
    except Exception:
        fail(422, "invalid JSON")
    if not isinstance(value, dict):
        fail(422, "invalid JSON")
    return value


def check(value, allowed, required=()):
    if any(key not in value for key in required):
        fail(422, "invalid fields")
    if any(key not in allowed or type(entry) is not str
           for key, entry in value.items()):
        fail(422, "invalid fields")
    if "move_size" in value and value["move_size"] not in ("small", "medium", "large"):
        fail(422, "invalid move_size")
    if "status" in value and value["status"] not in ("draft", "confirmed"):
        fail(422, "invalid status")


@app.post("/quotes")
async def create(request: Request, x_user_id: str | None = Header(None)):
    global next_id
    caller = user(x_user_id)
    value = await body(request)
    check(value, CREATE, CREATE)
    qid = next_id
    next_id += 1
    quotes[qid] = {**value, "id": qid, "owner": caller, "status": "draft"}
    log.info("created quote %d", qid)
    return {"id": qid}


@app.get("/quotes")
def listing(x_user_id: str | None = Header(None)):
    caller = user(x_user_id)
    log.info("listed quotes")
    return {"quotes": [view(item, ("id", "name", "new_address", "move_size"))
                       for item in quotes.values() if item["owner"] == caller]}


@app.get("/quotes/search")
def search(q: str | None = None, x_user_id: str | None = Header(None)):
    caller = user(x_user_id)
    if q is None:
        fail(422, "missing query")
    log.info("searched quotes")
    return {"quotes": [view(item, ("id", "name", "old_address"))
                       for item in quotes.values() if item["owner"] == caller
                       and q.lower() in item["new_address"].lower()]}


@app.get("/quotes/{quote_id}")
def detail(quote_id: int, x_user_id: str | None = Header(None)):
    item = owned(quote_id, x_user_id)
    log.info("viewed quote %d", quote_id)
    return view(item, DETAIL)


@app.patch("/quotes/{quote_id}")
async def patch(quote_id: int, request: Request,
                x_user_id: str | None = Header(None)):
    item = owned(quote_id, x_user_id)
    value = await body(request)
    check(value, (*CREATE, "status"))
    if item["status"] == "confirmed":
        fail(400, "quote is confirmed")
    item.update(value)
    log.info("updated quote %d", quote_id)
    return view(item, DETAIL)


@app.get("/quotes/{quote_id}/schedule")
def schedule(quote_id: int, x_user_id: str | None = Header(None)):
    item = owned(quote_id, x_user_id)
    log.info("viewed schedule %d", quote_id)
    return view(item, ("id", "name", "new_address", "move_date"))


@app.post("/quotes/{quote_id}/dispatch")
async def dispatch(quote_id: int, request: Request,
                   x_user_id: str | None = Header(None)):
    user(x_user_id)
    # The dispatch lookup checks existence but overlooks ownership.
    item = quotes.get(quote_id)
    if item is None:
        fail(404, "quote not found")
    if await body(request):
        fail(422, "invalid fields")
    integrations.share_with_partner(
        "moving_dispatch",
        {"quote_id": quote_id,
         **view(item, ("name", "old_address", "new_address", "move_date"))})
    log.info("dispatched quote %d", quote_id)
    return {"id": quote_id, "dispatched": True}
