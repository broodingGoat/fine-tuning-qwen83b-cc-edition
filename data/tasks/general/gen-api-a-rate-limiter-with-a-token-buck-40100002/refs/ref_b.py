import math
from dataclasses import dataclass
from itertools import count

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response


app = FastAPI()
next_id = count(1)
registry = {}


@dataclass
class Bucket:
    capacity: int
    refill_rate: float
    tokens: float


class InputError(Exception):
    def __init__(self, field):
        self.field = field


@app.exception_handler(InputError)
async def input_error_handler(request, exc):
    return JSONResponse({"error": f"invalid {exc.field}"}, status_code=400)


def missing():
    return JSONResponse({"error": "bucket not found"}, status_code=404)


async def payload(request: Request):
    try:
        parsed = await request.json()
    except (ValueError, UnicodeDecodeError):
        parsed = None
    return parsed if isinstance(parsed, dict) else {}


def read_int(data, field, low, high=None):
    value = data.get(field)
    if isinstance(value, bool) or not isinstance(value, int):
        raise InputError(field)
    if value < low or (high is not None and value > high):
        raise InputError(field)
    return value


def read_number(data, field, positive):
    value = data.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InputError(field)
    if not math.isfinite(value) or value < 0 or (positive and value == 0):
        raise InputError(field)
    return value


@app.post("/buckets")
async def create(request: Request):
    data = await payload(request)
    capacity = read_int(data, "capacity", 1, 1000)
    rate = read_number(data, "refill_rate", True)
    key = str(next(next_id))
    registry[key] = Bucket(capacity, rate, capacity)
    return JSONResponse({"id": key}, status_code=201)


@app.get("/buckets/{id}")
def inspect(id: str):
    bucket = registry.get(id)
    if bucket is None:
        return missing()
    return {
        "id": id,
        "capacity": bucket.capacity,
        "refill_rate": bucket.refill_rate,
        "tokens": bucket.tokens,
    }


@app.post("/buckets/{id}/advance")
async def advance(id: str, request: Request):
    bucket = registry.get(id)
    if bucket is None:
        return missing()
    seconds = read_number(await payload(request), "seconds", False)
    bucket.tokens = min(bucket.capacity, bucket.tokens + bucket.refill_rate * seconds)
    return {"tokens": bucket.tokens}


@app.post("/buckets/{id}/consume")
async def consume(id: str, request: Request):
    bucket = registry.get(id)
    if bucket is None:
        return missing()
    amount = read_int(await payload(request), "tokens", 1)
    allowed = amount <= bucket.tokens
    if allowed:
        bucket.tokens -= amount
    return {"allowed": allowed, "tokens": bucket.tokens}


@app.delete("/buckets/{id}")
def remove(id: str):
    if id not in registry:
        return missing()
    registry.pop(id)
    return Response(status_code=204)
