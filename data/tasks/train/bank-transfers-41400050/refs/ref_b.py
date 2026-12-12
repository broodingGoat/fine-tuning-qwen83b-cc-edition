import logging
from dataclasses import dataclass
from uuid import uuid4

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
logger = logging.getLogger("app")
ledger = {}

STRINGS = (
    "payee_name", "payee_account_number", "transfer_note",
    "receipt_email", "contact_phone", "status",
)
ALLOWED = set(STRINGS) | {"amount"}


@dataclass
class Transfer:
    id: str
    owner: str
    payee_name: str
    payee_account_number: str
    amount: float
    transfer_note: str
    receipt_email: str
    contact_phone: str
    status: str

    def detail(self):
        return {
            "id": self.id,
            "payee_name": self.payee_name,
            "payee_account_number": self.payee_account_number,
            "amount": self.amount,
            "status": self.status,
            "transfer_note": self.transfer_note,
        }

    def row(self):
        return {"id": self.id, "payee_name": self.payee_name,
                "amount": self.amount}

    def profile(self):
        return {"id": self.id, "payee_name": self.payee_name,
                "status": self.status}


def fail(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def caller(header):
    return header if isinstance(header, str) and header else None


def owned(key, user):
    transfer = ledger.get(key)
    if transfer and transfer.owner == user:
        return transfer
    return None


async def parse(request, complete=False):
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None, fail(422, "invalid JSON")
    if not isinstance(payload, dict):
        return None, fail(422, "invalid JSON")
    if complete and not ALLOWED.issubset(payload):
        return None, fail(422, "missing field")
    if any(key not in ALLOWED for key in payload):
        return None, fail(422, "invalid field")
    for field in STRINGS:
        if field in payload and not isinstance(payload[field], str):
            return None, fail(422, "invalid field")
    if "amount" in payload and type(payload["amount"]) not in (int, float):
        return None, fail(422, "invalid amount")
    if "status" in payload and payload["status"] not in ("draft", "ready"):
        return None, fail(422, "invalid status")
    return payload, None


@app.post("/transfers")
async def add_transfer(
    request: Request, x_user_id: str | None = Header(default=None)
):
    user = caller(x_user_id)
    if user is None:
        return fail(422, "missing user")
    fields, problem = await parse(request, complete=True)
    if problem is not None:
        return problem
    key = str(uuid4())
    ledger[key] = Transfer(id=key, owner=user, **fields)
    logger.info("created transfer")
    return JSONResponse(status_code=201, content={"id": key})


@app.get("/transfers")
def transfers(x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    if user is None:
        return fail(422, "missing user")
    logger.info("listed transfers")
    return [entry.row() for entry in ledger.values() if entry.owner == user]


@app.get("/transfers/search")
def find_transfers(
    name: str = "", x_user_id: str | None = Header(default=None)
):
    user = caller(x_user_id)
    if user is None:
        return fail(422, "missing user")
    logger.info("searched transfers")
    needle = name.casefold()
    return [
        entry.row() for entry in ledger.values()
        if entry.owner == user and needle in entry.payee_name.casefold()
    ]


@app.get("/transfers/{transfer_id}")
def transfer(transfer_id: str, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    if user is None:
        return fail(422, "missing user")
    entry = owned(transfer_id, user)
    if entry is None:
        return fail(404, "transfer not found")
    logger.info("viewed transfer")
    return entry.detail()


@app.get("/transfers/{transfer_id}/public-profile")
def transfer_profile(
    transfer_id: str, x_user_id: str | None = Header(default=None)
):
    user = caller(x_user_id)
    if user is None:
        return fail(422, "missing user")
    entry = owned(transfer_id, user)
    if entry is None:
        return fail(404, "transfer not found")
    logger.info("viewed transfer profile")
    return entry.profile()


@app.patch("/transfers/{transfer_id}")
async def revise_transfer(
    transfer_id: str, request: Request,
    x_user_id: str | None = Header(default=None),
):
    user = caller(x_user_id)
    if user is None:
        return fail(422, "missing user")
    entry = owned(transfer_id, user)
    if entry is None:
        return fail(404, "transfer not found")
    changes, problem = await parse(request)
    if problem is not None:
        return problem
    if entry.status == "ready":
        return fail(400, "transfer is ready")
    for field, value in changes.items():
        setattr(entry, field, value)
    logger.info("updated transfer")
    return entry.detail()


@app.delete("/transfers/{transfer_id}")
def remove_transfer(
    transfer_id: str, x_user_id: str | None = Header(default=None)
):
    user = caller(x_user_id)
    if user is None:
        return fail(422, "missing user")
    entry = owned(transfer_id, user)
    if entry is None:
        return fail(404, "transfer not found")
    if entry.status == "ready":
        return fail(400, "transfer is ready")
    ledger.pop(transfer_id)
    logger.info("deleted transfer")
    return Response(status_code=204)
