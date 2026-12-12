import json
import logging
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
events = logging.getLogger("app")
rows = {}
sequence = iter(range(1, 1_000_000_000))


@dataclass
class Receipt:
    id: int
    owner: str
    rider_name: str
    pickup: str
    dropoff: str
    email: str
    status: str

    def display(self):
        return {
            "id": self.id, "rider_name": self.rider_name,
            "pickup": self.pickup, "dropoff": self.dropoff,
            "email": self.email, "status": self.status,
        }


def failure(status, text):
    return JSONResponse({"error": text}, status_code=status)


def identity(request):
    return request.headers.get("X-User-Id") or None


async def fields(request, required, default_status=False):
    try:
        raw = await request.body()
        data = json.loads(raw)
    except (ValueError, UnicodeError):
        return None, failure(400, "Invalid receipt")
    if not isinstance(data, dict):
        return None, failure(400, "Invalid receipt")
    if any(type(data.get(name)) is not str for name in required):
        return None, failure(400, "Invalid receipt")
    if default_status:
        data = dict(data)
        data.setdefault("status", "draft")
        if type(data["status"]) is not str:
            return None, failure(400, "Invalid receipt")
    if data["status"] not in {"draft", "finalized"}:
        return None, failure(400, "status must be one of: draft, finalized")
    return data, None


def owned(rid, owner):
    item = rows.get(rid)
    return item if item is not None and item.owner == owner else None


@app.post("/receipts")
async def create(request: Request):
    owner = identity(request)
    if owner is None:
        return failure(400, "X-User-Id is required")
    data, problem = await fields(
        request, ("rider_name", "pickup", "dropoff", "email"), default_status=True
    )
    if problem is not None:
        return problem
    rid = next(sequence)
    rows[rid] = Receipt(
        rid, owner, data["rider_name"], data["pickup"],
        data["dropoff"], data["email"], data["status"],
    )
    events.info("receipt created")
    return JSONResponse({"id": rid}, status_code=201)


@app.get("/receipts/{receipt_id}")
async def read(receipt_id: int, request: Request):
    owner = identity(request)
    if owner is None:
        return failure(400, "X-User-Id is required")
    item = owned(receipt_id, owner)
    if item is None:
        return failure(404, "Receipt not found")
    events.info("receipt viewed")
    return item.display()


@app.patch("/receipts/{receipt_id}")
async def update(receipt_id: int, request: Request):
    owner = identity(request)
    if owner is None:
        return failure(400, "X-User-Id is required")
    data, problem = await fields(request, ("pickup", "dropoff", "status"))
    if problem is not None:
        return problem
    item = owned(receipt_id, owner)
    if item is None:
        return failure(404, "Receipt not found")
    if item.status == "finalized":
        return failure(409, "Receipt is finalized")
    item.pickup, item.dropoff, item.status = (
        data["pickup"], data["dropoff"], data["status"]
    )
    events.info("receipt changed")
    return item.display()


@app.delete("/receipts/{receipt_id}")
async def delete(receipt_id: int, request: Request):
    owner = identity(request)
    if owner is None:
        return failure(400, "X-User-Id is required")
    if owned(receipt_id, owner) is None:
        return failure(404, "Receipt not found")
    rows.pop(receipt_id)
    events.info("receipt deleted")
    return {"deleted": True}
