import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")


class Store:
    def __init__(self):
        self.rows = {}
        self.cached = {}
        self.next_id = 1
        self.hits = 0
        self.misses = 0


store = Store()


class RequestProblem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(RequestProblem)
async def handle_problem(request, problem):
    return JSONResponse(
        status_code=problem.status, content={"error": problem.message}
    )


def identity(request):
    value = request.headers.get("X-User-Id")
    if not value:
        raise RequestProblem(400, "missing user id")
    return value


async def questionnaire_input(request):
    try:
        obj = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise RequestProblem(400, "invalid request")
    if not isinstance(obj, dict):
        raise RequestProblem(400, "invalid request")

    result = {}
    for key in ("name", "dob"):
        if key not in obj or not isinstance(obj[key], str):
            raise RequestProblem(400, "invalid request")
        result[key] = obj[key]

    for key in ("conditions", "medications"):
        value = obj.get(key, [] if key == "medications" else None)
        if not isinstance(value, list) or not all(
            isinstance(entry, str) for entry in value
        ):
            raise RequestProblem(400, "invalid request")
        result[key] = value

    status = obj.get("status", "draft")
    if not isinstance(status, str):
        raise RequestProblem(400, "invalid request")
    if status not in {"draft", "ready"}:
        raise RequestProblem(422, "invalid status")
    result["status"] = status
    return result


def owned_row(record_id, user):
    row = store.rows.get(record_id)
    if row is None or row["user"] != user:
        raise RequestProblem(404, "not found")
    return row


@app.post("/questionnaires")
async def create(request: Request):
    user = identity(request)
    details = await questionnaire_input(request)
    record_id = store.next_id
    store.next_id += 1
    store.rows[record_id] = {"user": user, "details": details}
    log.info("questionnaire created")
    return {"id": record_id}


@app.get("/questionnaires/{record_id}")
async def read(record_id: int, request: Request):
    user = identity(request)
    cached = store.cached.get(record_id)
    if cached is not None:
        if cached["user"] != user:
            raise RequestProblem(404, "not found")
        store.hits += 1
        log.info("questionnaire cache hit")
        return {"id": record_id, **cached["details"]}

    store.misses += 1
    row = owned_row(record_id, user)
    store.cached[record_id] = {
        "user": row["user"],
        "details": row["details"].copy(),
    }
    log.info("questionnaire cache miss")
    return {"id": record_id, **row["details"]}


@app.put("/questionnaires/{record_id}")
async def update(record_id: int, request: Request):
    user = identity(request)
    details = await questionnaire_input(request)
    row = owned_row(record_id, user)
    if row["details"]["status"] == "ready":
        raise RequestProblem(409, "questionnaire is ready")
    row["details"] = details
    store.cached.pop(record_id, None)
    log.info("questionnaire updated")
    return {"id": record_id, **details}


@app.delete("/questionnaires/{record_id}")
async def delete(record_id: int, request: Request):
    user = identity(request)
    owned_row(record_id, user)
    store.rows.pop(record_id)
    # The cached copy is mistakenly left in place.
    log.info("questionnaire deleted")
    return {"deleted": True}


@app.get("/admin/cache/stats")
def statistics():
    return {
        "entries": len(store.cached),
        "hits": store.hits,
        "misses": store.misses,
    }
