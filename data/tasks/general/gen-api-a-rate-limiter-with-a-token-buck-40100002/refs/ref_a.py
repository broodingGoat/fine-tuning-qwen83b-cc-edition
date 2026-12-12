import math
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response


app = FastAPI()
buckets = {}


def error(message, status=400):
    return JSONResponse(status_code=status, content={"error": message})


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def integer(value, minimum, maximum=None):
    return (
        type(value) is int
        and value >= minimum
        and (maximum is None or value <= maximum)
    )


def number(value, minimum, strict=False):
    return (
        type(value) in (int, float)
        and math.isfinite(value)
        and (value > minimum if strict else value >= minimum)
    )


def lookup(bucket_id):
    return buckets.get(bucket_id)


@app.post("/buckets")
async def create_bucket(request: Request):
    data = await body_object(request)
    capacity = data.get("capacity")
    rate = data.get("refill_rate")
    if not integer(capacity, 1, 1000):
        return error("invalid capacity")
    if not number(rate, 0, strict=True):
        return error("invalid refill_rate")
    bucket_id = str(uuid4())
    buckets[bucket_id] = {
        "capacity": capacity,
        "refill_rate": rate,
        "tokens": capacity,
    }
    return JSONResponse(status_code=201, content={"id": bucket_id})


@app.get("/buckets/{id}")
def get_bucket(id: str):
    bucket = lookup(id)
    if bucket is None:
        return error("bucket not found", 404)
    return {"id": id, **bucket}


@app.post("/buckets/{id}/advance")
async def advance_bucket(id: str, request: Request):
    bucket = lookup(id)
    if bucket is None:
        return error("bucket not found", 404)
    data = await body_object(request)
    seconds = data.get("seconds")
    if not number(seconds, 0):
        return error("invalid seconds")
    bucket["tokens"] = min(
        bucket["capacity"], bucket["tokens"] + seconds * bucket["refill_rate"]
    )
    return {"tokens": bucket["tokens"]}


@app.post("/buckets/{id}/consume")
async def consume_bucket(id: str, request: Request):
    bucket = lookup(id)
    if bucket is None:
        return error("bucket not found", 404)
    data = await body_object(request)
    amount = data.get("tokens")
    if not integer(amount, 1):
        return error("invalid tokens")
    allowed = bucket["tokens"] >= amount
    if allowed:
        bucket["tokens"] -= amount
    return {"allowed": allowed, "tokens": bucket["tokens"]}


@app.delete("/buckets/{id}")
def delete_bucket(id: str):
    if id not in buckets:
        return error("bucket not found", 404)
    del buckets[id]
    return Response(status_code=204)
