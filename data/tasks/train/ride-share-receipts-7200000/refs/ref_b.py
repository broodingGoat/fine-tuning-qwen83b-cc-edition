import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
import integrations

app = FastAPI()
logger = logging.getLogger("app")
store = {"receipts": {}, "supplies": {}, "sent": {}}
seq = {"receipt": 0, "supplies": 0}
TEXT = ("rider_name", "pickup", "dropoff", "receipt_email")
EDITABLE = set(TEXT) | {"round_trip"}
CODES = ("water", "snack", "charger")


def error(code, text):
    return JSONResponse({"error": text}, status_code=code)


def identity(req):
    return req.headers.get("X-User-Id")


def lookup(req, rid):
    if not identity(req):
        return None, error(400, "missing user")
    receipt = store["receipts"].get(rid)
    if receipt is None or receipt["owner_id"] != identity(req):
        return None, error(404, "not found")
    return receipt, None


async def payload(req):
    try:
        value = await req.json()
        return value if isinstance(value, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


def check_receipt_fields(value, creating=False):
    if value is None or set(value) - EDITABLE:
        return False
    if creating and not {"rider_name", "pickup", "dropoff"} <= set(value):
        return False
    return all(
        (type(field) is bool if key == "round_trip" else isinstance(field, str))
        for key, field in value.items()
    )


def allocate(kind):
    seq[kind] += 1
    return seq[kind]


def public_receipt(receipt):
    return {key: receipt[key] for key in (
        "id", "owner_id", "rider_name", "pickup", "dropoff",
        "round_trip", "receipt_email"
    )}


def public_supply(supply):
    return {
        "id": supply["id"], "receipt_id": supply["receipt_id"],
        "items": [dict(line) for line in supply["items"]],
        "total_quantity": supply["total_quantity"],
    }


@app.post("/receipts", status_code=201)
async def create_receipt(req: Request):
    if not identity(req):
        return error(400, "missing user")
    fields = await payload(req)
    if not check_receipt_fields(fields, creating=True):
        return error(400, "invalid input")
    rid = allocate("receipt")
    receipt = {
        "id": rid, "owner_id": identity(req),
        "round_trip": False, "receipt_email": "",
    }
    receipt.update(fields)
    store["receipts"][rid] = receipt
    logger.info("created receipt %s", rid)
    return {"id": rid}


@app.get("/receipts/{rid}")
async def get_receipt(rid: int, req: Request):
    receipt, problem = lookup(req, rid)
    if problem is not None:
        return problem
    return public_receipt(receipt)


@app.put("/receipts/{rid}")
async def change_receipt(rid: int, req: Request):
    receipt, problem = lookup(req, rid)
    if problem is not None:
        return problem
    fields = await payload(req)
    if not check_receipt_fields(fields):
        return error(400, "invalid input")
    if any(s["receipt_id"] == rid for s in store["supplies"].values()):
        return error(409, "receipt locked")
    receipt.update(fields)
    logger.info("updated receipt %s", rid)
    return public_receipt(receipt)


@app.post("/receipts/{rid}/supplies", status_code=201)
async def request_supplies(rid: int, req: Request):
    receipt, problem = lookup(req, rid)
    if problem is not None:
        return problem
    fields = await payload(req)
    if fields is None or set(fields) != {"items"}:
        return error(400, "invalid input")
    lines = fields["items"]
    if not isinstance(lines, list) or len(lines) == 0:
        return error(400, "invalid input")
    for line in lines:
        if not isinstance(line, dict) or set(line) != {"item_code", "quantity"}:
            return error(400, "invalid input")
        if not isinstance(line["item_code"], str):
            return error(400, "invalid input")
        if line["item_code"] not in CODES:
            return error(422, "invalid item_code")
        if type(line["quantity"]) is not int or line["quantity"] < 1:
            return error(400, "invalid input")
    sid = allocate("supplies")
    supply = {
        "id": sid, "receipt_id": rid,
        "items": [dict(line) for line in lines],
        "total_quantity": sum(line["quantity"] for line in lines),
    }
    store["supplies"][sid] = supply
    if receipt["receipt_email"]:
        integrations.send_email(
            receipt["receipt_email"], "Supplies request received",
            f"Supplies request {sid}: total_quantity {supply['total_quantity']}",
        )
        store["sent"].setdefault(rid, set()).add("email")
    logger.info("created supplies %s for receipt %s", sid, rid)
    return {
        "id": sid, "receipt_id": rid,
        "total_quantity": supply["total_quantity"],
    }


@app.get("/receipts/{rid}/data")
async def receipt_data(rid: int, req: Request):
    receipt, problem = lookup(req, rid)
    if problem is not None:
        return problem
    children = [
        public_supply(supply)
        for supply in store["supplies"].values()
        if supply["receipt_id"] == rid
    ]
    return {
        "receipt": public_receipt(receipt),
        "supplies": children,
        "sent_to": sorted(store["sent"].get(rid, set())),
    }
