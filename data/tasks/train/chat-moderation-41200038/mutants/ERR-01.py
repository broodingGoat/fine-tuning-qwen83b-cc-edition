import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
detail_cache = {}
next_id = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body_object(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


@app.post("/messages")
async def create_message(request: Request):
    global next_id
    if not request.headers.get("X-User-Id"):
        return error(401, "missing user")
    body = await body_object(request)
    if body is None or any(
        not isinstance(body.get(key), str)
        for key in ("username", "ip", "message_text")
    ) or not isinstance(body.get("queue_tag", "general"), str):
        return error(422, "invalid input")

    mid = next_id
    next_id += 1
    records[mid] = {
        "id": mid,
        "username": body["username"],
        "ip": body["ip"],
        "message_text": body["message_text"],
        "queue_tag": body.get("queue_tag", "general"),
        "status": "pending",
    }
    log.info("message created id=%s", mid)
    return JSONResponse(
        status_code=201, content={"id": mid, "status": "pending"}
    )


@app.get("/admin/queue/{id}")
async def queue_detail(id: int):
    record = records.get(id)
    if record is None:
        return error(404, "not found")
    if id not in detail_cache:
        detail_cache[id] = record.copy()
    log.info("queue detail read id=%s", id)
    return detail_cache[id].copy()


@app.post("/admin/queue/{id}/review")
async def review_message(id: int, request: Request):
    record = records.get(id)
    if record is None:
        return error(404, "not found")
    body = await body_object(request)
    if body is None or not isinstance(body.get("decision"), str):
        return error(422, "invalid input")
    decision = body["decision"]
    if decision not in ("approved", "rejected"):
        return error(422, "invalid decision")
    if record["status"] != "pending":
        return error(409, f"already reviewed: {record['message_text']}")

    record["status"] = decision
    detail_cache.pop(id, None)
    log.info("message reviewed id=%s", id)
    return {"id": id, "status": decision}
