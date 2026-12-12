import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
receipts = {}
next_id = 1


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def fields(request, names):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    if any(name not in data or not isinstance(data[name], str) for name in names):
        return None
    return data


def owner(request):
    return request.headers.get("X-User-Id") or None


def find(receipt_id, user):
    item = receipts.get(receipt_id)
    return item if item is not None and item["owner"] == user else None


@app.post("/receipts")
async def create_receipt(request: Request):
    global next_id
    user = owner(request)
    if user is None:
        return error(422, "invalid request")
    data = await fields(request, ("rider_name", "pickup", "dropoff", "email"))
    if data is None:
        return error(422, "invalid request")
    receipt_id = next_id
    next_id += 1
    receipts[receipt_id] = {
        "owner": user,
        "rider_name": data["rider_name"],
        "pickup": data["pickup"],
        "dropoff": data["dropoff"],
        "email": data["email"],
        "status": "draft",
    }
    logger.info("receipt created id=%s", receipt_id)
    return JSONResponse({"id": receipt_id}, status_code=201)


@app.get("/receipts/{receipt_id}")
async def view_receipt(receipt_id: int, request: Request):
    user = owner(request)
    if user is None:
        return error(422, "invalid request")
    item = find(receipt_id, user)
    if item is None:
        return error(404, "receipt not found")
    logger.info("receipt viewed id=%s", receipt_id)
    return {
        "id": receipt_id,
        **{key: item[key] for key in ("rider_name", "pickup", "dropoff", "email", "status")},
    }


@app.patch("/receipts/{receipt_id}/status")
async def change_status(receipt_id: int, request: Request):
    user = owner(request)
    if user is None:
        return error(422, "invalid request")
    item = find(receipt_id, user)
    if item is None:
        return error(404, "receipt not found")
    data = await fields(request, ("status",))
    if data is None:
        return error(422, "invalid request")
    if data["status"] not in ("draft", "final"):
        return error(422, "invalid status")
    if item["status"] == "final":
        return error(400, f"receipt is final for {item['email']}")
    item["status"] = data["status"]
    logger.info("receipt updated id=%s status=%s", receipt_id, item["status"])
    return {"id": receipt_id, "status": item["status"]}
