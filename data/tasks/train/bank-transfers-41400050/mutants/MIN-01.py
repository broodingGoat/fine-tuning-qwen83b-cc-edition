import logging
from uuid import uuid4

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
log = logging.getLogger("app")
records = {}
TEXT = {
    "payee_name", "payee_account_number", "transfer_note",
    "receipt_email", "contact_phone", "status",
}
INPUT = TEXT | {"amount"}
DETAIL = (
    "id", "payee_name", "payee_account_number", "amount",
    "status", "transfer_note",
)
SUMMARY = ("id", "payee_name", "amount")
PROFILE = ("id", "payee_name", "status")


def error(code, message):
    return JSONResponse({"error": message}, status_code=code)


def identity(value):
    if not isinstance(value, str) or not value:
        return None
    return value


async def body_fields(request, required):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None, error(422, "invalid JSON")
    if not isinstance(data, dict):
        return None, error(422, "invalid JSON")
    if required - data.keys():
        return None, error(422, "missing field")
    for key, value in data.items():
        if key not in INPUT:
            return None, error(422, "invalid field")
        if key in TEXT and not isinstance(value, str):
            return None, error(422, "invalid field")
        if key == "amount" and (
            isinstance(value, bool) or not isinstance(value, (int, float))
        ):
            return None, error(422, "invalid amount")
    if "status" in data and data["status"] not in ("draft", "ready"):
        return None, error(422, "invalid status")
    return data, None


def get_owned(transfer_id, owner):
    item = records.get(transfer_id)
    return item if item is not None and item["owner"] == owner else None


def view(item, fields):
    return {key: item[key] for key in fields}


@app.post("/transfers")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    owner = identity(x_user_id)
    if owner is None:
        return error(422, "missing user")
    data, failure = await body_fields(request, INPUT)
    if failure is not None:
        return failure
    transfer_id = str(uuid4())
    records[transfer_id] = {"id": transfer_id, "owner": owner, **data}
    log.info("transfer created")
    return JSONResponse({"id": transfer_id}, status_code=201)


@app.get("/transfers")
def list_transfers(x_user_id: str | None = Header(default=None)):
    owner = identity(x_user_id)
    if owner is None:
        return error(422, "missing user")
    log.info("transfers listed")
    return [view(item, SUMMARY) for item in records.values()
            if item["owner"] == owner]


@app.get("/transfers/search")
def search(name: str = "", x_user_id: str | None = Header(default=None)):
    owner = identity(x_user_id)
    if owner is None:
        return error(422, "missing user")
    log.info("transfers searched")
    return [view(item, SUMMARY) for item in records.values()
            if item["owner"] == owner
            and name.casefold() in item["payee_name"].casefold()]


@app.get("/transfers/{transfer_id}")
def detail(transfer_id: str, x_user_id: str | None = Header(default=None)):
    owner = identity(x_user_id)
    if owner is None:
        return error(422, "missing user")
    item = get_owned(transfer_id, owner)
    if item is None:
        return error(404, "transfer not found")
    log.info("transfer viewed")
    return {key: value for key, value in item.items() if key != "owner"}


@app.get("/transfers/{transfer_id}/public-profile")
def public_profile(
    transfer_id: str, x_user_id: str | None = Header(default=None)
):
    owner = identity(x_user_id)
    if owner is None:
        return error(422, "missing user")
    item = get_owned(transfer_id, owner)
    if item is None:
        return error(404, "transfer not found")
    log.info("transfer profile viewed")
    return view(item, PROFILE)


@app.patch("/transfers/{transfer_id}")
async def update(
    transfer_id: str, request: Request,
    x_user_id: str | None = Header(default=None),
):
    owner = identity(x_user_id)
    if owner is None:
        return error(422, "missing user")
    item = get_owned(transfer_id, owner)
    if item is None:
        return error(404, "transfer not found")
    data, failure = await body_fields(request, set())
    if failure is not None:
        return failure
    if item["status"] == "ready":
        return error(400, "transfer is ready")
    item.update(data)
    log.info("transfer updated")
    return view(item, DETAIL)


@app.delete("/transfers/{transfer_id}")
def delete(transfer_id: str, x_user_id: str | None = Header(default=None)):
    owner = identity(x_user_id)
    if owner is None:
        return error(422, "missing user")
    item = get_owned(transfer_id, owner)
    if item is None:
        return error(404, "transfer not found")
    if item["status"] == "ready":
        return error(400, "transfer is ready")
    del records[transfer_id]
    log.info("transfer deleted")
    return Response(status_code=204)
