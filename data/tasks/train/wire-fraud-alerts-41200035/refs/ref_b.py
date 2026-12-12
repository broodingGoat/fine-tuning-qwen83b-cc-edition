import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
_store = {}
_sequence = iter(range(1, 1_000_000_000))


class RequestProblem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(RequestProblem)
async def handle_problem(request, exc):
    return JSONResponse(
        status_code=exc.status,
        content={"error": exc.message},
    )


def fail(status, message):
    raise RequestProblem(status, message)


def identity(request):
    user = request.headers.get("X-User-Id", "")
    if not user.strip():
        fail(400, "missing user")
    return user


async def payload(request):
    try:
        parsed = await request.json()
    except (ValueError, UnicodeError):
        fail(400, "invalid input")
    if not isinstance(parsed, dict):
        fail(400, "invalid input")
    return parsed


def locate(raw, user):
    try:
        number = int(raw)
    except ValueError:
        fail(400, "invalid id")
    row = _store.get(number)
    if row is None or row["user"] != user:
        fail(404, "not found")
    return row


def required_string(data, field):
    value = data.get(field)
    if not isinstance(value, str):
        fail(400, "invalid input")
    return value


@app.post("/transfers")
async def add(request: Request):
    user = identity(request)
    data = await payload(request)
    account = required_string(data, "account_number")
    party = required_string(data, "counterparty")
    amount = data.get("amount")
    note = data.get("transfer_note", "")
    if type(amount) not in (int, float) or not isinstance(note, str):
        fail(400, "invalid input")

    number = next(_sequence)
    _store[number] = {
        "user": user,
        "account_number": account,
        "counterparty": party,
        "amount": amount,
        "transfer_note": note,
        "status": "open",
    }
    log.info("created transfer %d", number)
    return {"id": number}


@app.get("/transfers/{id}")
async def view(id: str, request: Request):
    row = locate(id, identity(request))
    log.info("viewed transfer %s", id)
    return {
        "id": int(id),
        "account_number": row["account_number"],
        "counterparty": row["counterparty"],
        "amount": row["amount"],
        "transfer_note": row["transfer_note"],
        "status": row["status"],
    }


@app.post("/transfers/{id}/close")
async def finish(id: str, request: Request):
    row = locate(id, identity(request))
    if row["status"] == "closed":
        fail(409, "transfer already closed")
    row["status"] = "closed"
    log.info("closed transfer %s", id)
    return {"id": int(id), "status": "closed"}


@app.post("/exports")
async def batch_export(request: Request):
    user = identity(request)
    data = await payload(request)
    numbers = data.get("transfer_ids")
    layout = data.get("layout")
    if (
        not isinstance(numbers, list)
        or len(numbers) == 0
        or any(type(number) is not int for number in numbers)
        or not isinstance(layout, str)
    ):
        fail(400, "invalid input")
    if layout not in {"compact", "full"}:
        fail(422, "invalid layout")

    rows = [locate(str(number), user) for number in numbers]
    if any(row["status"] != "closed" for row in rows):
        fail(409, "transfer is open")

    fields = ["counterparty", "amount"]
    if layout == "full":
        fields = ["account_number", *fields, "transfer_note"]
    output = [
        {"id": number, **{field: row[field] for field in fields}}
        for number, row in zip(numbers, rows)
    ]
    log.info("exported %d transfers", len(output))
    return {"layout": layout, "rows": output}
