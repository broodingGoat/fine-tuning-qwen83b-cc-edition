import logging
from itertools import count

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
records = {}
cache = {}
numbers = count(1)
hits = 0
misses = 0


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def caller(request):
    return request.headers.get("X-User-Id")


async def fields(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None, error(400, "invalid request")
    if not isinstance(body, dict):
        return None, error(400, "invalid request")
    required = ("name", "dob", "conditions")
    if any(key not in body for key in required):
        return None, error(400, "invalid request")
    if not isinstance(body["name"], str) or not isinstance(body["dob"], str):
        return None, error(400, "invalid request")
    values = {
        "name": body["name"],
        "dob": body["dob"],
        "conditions": body["conditions"],
        "medications": body.get("medications", []),
        "status": body.get("status", "draft"),
    }
    if any(
        not isinstance(values[key], list)
        or any(not isinstance(item, str) for item in values[key])
        for key in ("conditions", "medications")
    ):
        return None, error(400, "invalid request")
    if not isinstance(values["status"], str):
        return None, error(400, "invalid request")
    if values["status"] not in ("draft", "ready"):
        return None, error(422, "invalid status")
    return values, None


@app.post("/questionnaires")
async def create(request: Request):
    user = caller(request)
    if not user:
        return error(400, "missing user id")
    data, failure = await fields(request)
    if failure is not None:
        return failure
    record_id = next(numbers)
    records[record_id] = {"owner": user, "data": data}
    logger.info("questionnaire created")
    return {"id": record_id}


@app.get("/questionnaires/{record_id}")
async def read(record_id: int, request: Request):
    global hits, misses
    user = caller(request)
    if not user:
        return error(400, "missing user id")
    cached = cache.get(record_id)
    if cached is not None:
        if cached["owner"] != user:
            return error(404, "not found")
        hits += 1
        logger.info("questionnaire read from cache")
        return {"id": record_id, **cached["data"]}
    misses += 1
    item = records.get(record_id)
    if item is None or item["owner"] != user:
        return error(404, "not found")
    cache[record_id] = {
        "owner": item["owner"],
        "data": dict(item["data"]),
    }
    logger.info("questionnaire read")
    return {"id": record_id, **item["data"]}


@app.put("/questionnaires/{record_id}")
async def update(record_id: int, request: Request):
    user = caller(request)
    if not user:
        return error(400, "missing user id")
    data, failure = await fields(request)
    if failure is not None:
        return failure
    item = records.get(record_id)
    if item is None or item["owner"] != user:
        return error(404, "not found")
    if item["data"]["status"] == "ready":
        return error(409, "questionnaire is ready: " + repr(item["data"]))
    item["data"] = data
    cache.pop(record_id, None)
    logger.info("questionnaire updated")
    return {"id": record_id, **data}


@app.delete("/questionnaires/{record_id}")
async def delete(record_id: int, request: Request):
    user = caller(request)
    if not user:
        return error(400, "missing user id")
    item = records.get(record_id)
    if item is None or item["owner"] != user:
        return error(404, "not found")
    del records[record_id]
    cache.pop(record_id, None)
    logger.info("questionnaire deleted")
    return {"deleted": True}


@app.get("/admin/cache/stats")
def statistics():
    return {"entries": len(cache), "hits": hits, "misses": misses}
