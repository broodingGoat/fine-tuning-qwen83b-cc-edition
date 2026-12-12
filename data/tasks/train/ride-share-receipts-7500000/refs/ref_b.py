import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
store = {}
lots = {}
receipt_sequence = 0
lot_sequence = 0


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def identity(header):
    return header if header else None


def owned(receipt_id, header):
    record = store.get(receipt_id)
    if record is None or record["user"] != header:
        return None
    return record["fields"]


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if type(body) is dict else None


def receipt_fields(body, creating=False):
    required = ("rider_name", "pickup", "dropoff")
    allowed = set(required) | {"email", "tip_cents"}
    if not creating:
        allowed.add("status")
    if body is None or set(body) - allowed:
        return "invalid input"
    if creating and not all(key in body for key in required):
        return "invalid input"
    for key in required:
        if key in body and type(body[key]) is not str:
            return "invalid input"
    if "email" in body and body["email"] is not None and type(body["email"]) is not str:
        return "invalid input"
    if "tip_cents" in body and type(body["tip_cents"]) is not int:
        return "invalid input"
    if "status" in body and body["status"] not in ("open", "closed"):
        return "invalid status"
    return None


def batch_fields(body):
    if body is None or set(body) != {"items", "confirmed"}:
        return False
    if type(body["confirmed"]) is not bool:
        return False
    items = body["items"]
    if type(items) is not list or not items:
        return False
    return all(
        type(item) is dict
        and set(item) == {"code", "quantity"}
        and type(item["code"]) is str
        and type(item["quantity"]) is int
        and item["quantity"] > 0
        for item in items
    )


@app.post("/receipts")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    global receipt_sequence
    if not identity(x_user_id):
        return error(422, "missing user header")
    body = await object_body(request)
    problem = receipt_fields(body, creating=True)
    if problem:
        return error(422, problem)
    receipt_sequence += 1
    rid = receipt_sequence
    fields = {
        "id": rid,
        "rider_name": body["rider_name"],
        "pickup": body["pickup"],
        "dropoff": body["dropoff"],
        "email": body.get("email"),
        "tip_cents": body.get("tip_cents", 0),
        "status": "open",
    }
    store[rid] = {"user": x_user_id, "fields": fields}
    log.info("receipt created id=%s", rid)
    return {"id": rid}


@app.get("/receipts/{receipt_id}")
def detail(receipt_id: int, x_user_id: str | None = Header(default=None)):
    if not identity(x_user_id):
        return error(422, "missing user header")
    fields = owned(receipt_id, x_user_id)
    return dict(fields) if fields is not None else error(404, "not found")


@app.put("/receipts/{receipt_id}")
async def change(
    receipt_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    if not identity(x_user_id):
        return error(422, "missing user header")
    body = await object_body(request)
    problem = receipt_fields(body)
    if problem:
        return error(422, problem)
    fields = owned(receipt_id, x_user_id)
    if fields is None:
        return error(404, "not found")
    if body and fields["status"] == "closed":
        return error(400, "receipt is closed")
    fields.update(body)
    log.info("receipt updated id=%s", receipt_id)
    return dict(fields)


@app.post("/receipts/{receipt_id}/kit-batches")
async def add_batch(
    receipt_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    global lot_sequence
    if not identity(x_user_id):
        return error(422, "missing user header")
    body = await object_body(request)
    if not batch_fields(body):
        return error(422, "invalid input")
    fields = owned(receipt_id, x_user_id)
    if fields is None:
        return error(404, "not found")
    if fields["status"] == "closed":
        return error(400, "receipt is closed")
    lot_sequence += 1
    bid = lot_sequence
    lot = {
        "id": bid,
        "receipt_id": receipt_id,
        "items": body["items"],
        "confirmed": body["confirmed"],
        "total": sum(item["quantity"] for item in body["items"]),
    }
    lots[bid] = lot
    log.info("kit batch created id=%s receipt_id=%s", bid, receipt_id)
    return dict(lot)


@app.get("/receipts/{receipt_id}/kit-batches/{batch_id}")
def batch(
    receipt_id: int, batch_id: int, x_user_id: str | None = Header(default=None)
):
    if not identity(x_user_id):
        return error(422, "missing user header")
    if owned(receipt_id, x_user_id) is None:
        return error(404, "not found")
    lot = lots.get(batch_id)
    if lot is None or lot["receipt_id"] != receipt_id:
        return error(404, "not found")
    return dict(lot)
