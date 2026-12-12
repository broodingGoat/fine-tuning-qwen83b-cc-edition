import logging
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
audit = logging.getLogger("app")


@dataclass
class Receipt:
    owner: str
    rider_name: str
    pickup: str
    dropoff: str
    email: str
    status: str = "draft"


store: dict[int, Receipt] = {}


def failure(code: int, description: str):
    return JSONResponse(status_code=code, content={"error": description})


def identity(request: Request):
    return request.headers.get("X-User-Id") or None


async def payload(request: Request):
    try:
        result = await request.json()
        return result if isinstance(result, dict) else {}
    except (ValueError, UnicodeDecodeError):
        return {}


def lookup(number: int, who: str):
    receipt = store.get(number)
    if receipt is None or receipt.owner != who:
        return None
    return receipt


@app.post("/receipts")
async def new(request: Request):
    who = identity(request)
    if not who:
        return failure(422, "invalid request")
    data = await payload(request)
    required = ("rider_name", "pickup", "dropoff", "email")
    if not all(type(data.get(key)) is str for key in required):
        return failure(422, "invalid request")
    number = len(store) + 1
    store[number] = Receipt(who, *(data[key] for key in required))
    audit.info("receipt created %d", number)
    return JSONResponse(status_code=201, content={"id": number})


@app.get("/receipts/{id}")
async def show(id: int, request: Request):
    who = identity(request)
    if not who:
        return failure(422, "invalid request")
    receipt = lookup(id, who)
    if receipt is None:
        return failure(404, "receipt not found")
    audit.info("receipt viewed %d", id)
    return {
        "id": id,
        "rider_name": receipt.rider_name,
        "pickup": receipt.pickup,
        "dropoff": receipt.dropoff,
        "email": receipt.email,
        "status": receipt.status,
    }


@app.patch("/receipts/{id}/status")
async def revise(id: int, request: Request):
    who = identity(request)
    if not who:
        return failure(422, "invalid request")
    receipt = lookup(id, who)
    if receipt is None:
        return failure(404, "receipt not found")
    data = await payload(request)
    status = data.get("status")
    if type(status) is not str:
        return failure(422, "invalid request")
    if status not in {"draft", "final"}:
        return failure(422, "invalid status")
    if receipt.status == "final":
        return failure(400, "receipt is final")
    receipt.status = status
    audit.info("receipt updated %d status=%s", id, status)
    return {"id": id, "status": status}
