import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
transfers = {}
next_id = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def caller(request):
    value = request.headers.get("X-User-Id")
    return value if value and value.strip() else None


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def record_id(raw):
    try:
        return int(raw)
    except ValueError:
        return None


def owned(raw, user):
    number = record_id(raw)
    if number is None:
        return None, error(400, "invalid id")
    item = transfers.get(number)
    if item is None or item["owner"] != user:
        return None, error(404, "not found")
    return item, None


@app.post("/transfers")
async def create_transfer(request: Request):
    global next_id
    user = caller(request)
    if user is None:
        return error(400, "missing user")
    data = await body_object(request)
    if data is None:
        return error(400, "invalid input")
    account = data.get("account_number")
    counterparty = data.get("counterparty")
    amount = data.get("amount")
    note = data.get("transfer_note", "")
    if (
        not isinstance(account, str)
        or not isinstance(counterparty, str)
        or isinstance(amount, bool)
        or not isinstance(amount, (int, float))
        or not isinstance(note, str)
    ):
        return error(400, "invalid input")
    number = next_id
    next_id += 1
    transfers[number] = {
        "id": number,
        "owner": user,
        "account_number": account,
        "counterparty": counterparty,
        "amount": amount,
        "transfer_note": note,
        "status": "open",
    }
    logger.info("transfer created id=%s", number)
    return {"id": number}


@app.get("/transfers/{id}")
async def get_transfer(id: str, request: Request):
    user = caller(request)
    if user is None:
        return error(400, "missing user")
    item, failure = owned(id, user)
    if failure is not None:
        return failure
    logger.info("transfer read id=%s", item["id"])
    return {key: item[key] for key in (
        "id", "account_number", "counterparty", "amount", "transfer_note", "status"
    )}


@app.post("/transfers/{id}/close")
async def close_transfer(id: str, request: Request):
    user = caller(request)
    if user is None:
        return error(400, "missing user")
    item, failure = owned(id, user)
    if failure is not None:
        return failure
    if item["status"] != "open":
        return error(409, "transfer already closed")
    item["status"] = "closed"
    logger.info("transfer closed id=%s", item["id"])
    return {"id": item["id"], "status": "closed"}


@app.post("/exports")
async def export_transfers(request: Request):
    user = caller(request)
    if user is None:
        return error(400, "missing user")
    data = await body_object(request)
    if data is None:
        return error(400, "invalid input")
    ids = data.get("transfer_ids")
    layout = data.get("layout")
    if (
        not isinstance(ids, list)
        or not ids
        or any(isinstance(i, bool) or not isinstance(i, int) for i in ids)
        or not isinstance(layout, str)
    ):
        return error(400, "invalid input")
    if layout not in ("compact", "full"):
        return error(422, "invalid layout")
    selected = []
    for number in ids:
        item = transfers.get(number)
        if item is None or item["owner"] != user:
            return error(404, "not found")
        selected.append(item)
    if any(item["status"] != "closed" for item in selected):
        open_item = next(item for item in selected if item["status"] != "closed")
        return error(
            409,
            f"Cannot export {open_item['account_number']} for "
            f"{open_item['counterparty']}: {open_item['transfer_note']}",
        )
    keys = (
        ("id", "counterparty", "amount") if layout == "compact"
        else ("id", "account_number", "counterparty", "amount", "transfer_note")
    )
    logger.info("transfer export count=%s", len(selected))
    return {
        "layout": layout,
        "rows": [{key: item[key] for key in keys} for item in selected],
    }
