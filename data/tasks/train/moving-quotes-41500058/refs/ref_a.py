import logging

from fastapi import FastAPI, Header, HTTPException, Request

import integrations

app = FastAPI()
log = logging.getLogger("app")
quotes = {}
next_id = 1

CREATE = ("name", "old_address", "new_address", "phone", "contact_email",
          "move_date", "move_notes", "move_size")
DETAIL = ("id", "name", "old_address", "new_address", "phone", "move_size", "status")
SIZES = {"small", "medium", "large"}
STATUSES = {"draft", "confirmed"}


def error(code, text):
    raise HTTPException(status_code=code, detail=text)


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=exc.status_code, content={"error": str(exc.detail)})


def user(x_user_id):
    if not x_user_id:
        error(422, "missing user")
    return x_user_id


def owned(qid, identity):
    item = quotes.get(qid)
    if item is None or item["owner"] != user(identity):
        error(404, "quote not found")
    return item


def view(item, fields):
    return {field: item[field] for field in fields}


async def body(request):
    try:
        result = await request.json()
    except Exception:
        error(422, "invalid JSON")
    if not isinstance(result, dict):
        error(422, "invalid JSON")
    return result


def validate(data, required=(), allowed=()):
    if any(key not in data for key in required) or any(
        key not in allowed or type(value) is not str for key, value in data.items()
    ):
        error(422, "invalid fields")
    if "move_size" in data and data["move_size"] not in SIZES:
        error(422, "invalid move_size")
    if "status" in data and data["status"] not in STATUSES:
        error(422, "invalid status")


@app.post("/quotes")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    global next_id
    identity = user(x_user_id)
    data = await body(request)
    validate(data, CREATE, CREATE)
    qid = next_id
    next_id += 1
    quotes[qid] = {**data, "id": qid, "owner": identity, "status": "draft"}
    log.info("quote created id=%s", qid)
    return {"id": qid}


@app.get("/quotes")
def list_quotes(x_user_id: str | None = Header(default=None)):
    identity = user(x_user_id)
    log.info("quotes listed")
    return {"quotes": [view(item, ("id", "name", "new_address", "move_size"))
                       for item in quotes.values() if item["owner"] == identity]}


@app.get("/quotes/search")
def search(q: str | None = None, x_user_id: str | None = Header(default=None)):
    identity = user(x_user_id)
    if q is None:
        error(422, "missing query")
    log.info("quotes searched")
    return {"quotes": [view(item, ("id", "name", "old_address"))
                       for item in quotes.values()
                       if item["owner"] == identity and q.lower() in item["new_address"].lower()]}


@app.get("/quotes/{quote_id}")
def detail(quote_id: int, x_user_id: str | None = Header(default=None)):
    item = owned(quote_id, x_user_id)
    log.info("quote viewed id=%s", quote_id)
    return view(item, DETAIL)


@app.patch("/quotes/{quote_id}")
async def patch(quote_id: int, request: Request,
                x_user_id: str | None = Header(default=None)):
    item = owned(quote_id, x_user_id)
    data = await body(request)
    validate(data, allowed=(*CREATE, "status"))
    if item["status"] == "confirmed":
        error(400, "quote is confirmed")
    item.update(data)
    log.info("quote updated id=%s", quote_id)
    return view(item, DETAIL)


@app.get("/quotes/{quote_id}/schedule")
def schedule(quote_id: int, x_user_id: str | None = Header(default=None)):
    item = owned(quote_id, x_user_id)
    log.info("schedule viewed id=%s", quote_id)
    return view(item, ("id", "name", "new_address", "move_date"))


@app.post("/quotes/{quote_id}/dispatch")
async def dispatch(quote_id: int, request: Request,
                   x_user_id: str | None = Header(default=None)):
    item = owned(quote_id, x_user_id)
    if await body(request) != {}:
        error(422, "invalid fields")
    integrations.share_with_partner(
        "moving_dispatch",
        {"quote_id": quote_id, **view(item, ("name", "old_address",
                                           "new_address", "move_date"))})
    log.info("quote dispatched id=%s", quote_id)
    return {"id": quote_id, "dispatched": True}
