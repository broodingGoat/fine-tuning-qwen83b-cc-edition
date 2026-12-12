import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
app.state.records = {}
app.state.orders = {}
app.state.next_record_id = 1
app.state.next_order_id = 1
logger = logging.getLogger("app")


def problem(code, text):
    return JSONResponse({"error": text}, status_code=code)


def find(number, caller):
    saved = app.state.records.get(number)
    return saved if saved is not None and saved["owner_user_id"] == caller else None


async def payload(request):
    try:
        obj = await request.json()
        return obj if type(obj) is dict else None
    except (ValueError, UnicodeDecodeError):
        return None


def text(value, required=False):
    return type(value) is str and (not required or bool(value.strip()))


def application_is_valid(values, creating):
    required = ("name", "email") if creating else ()
    if any(not text(values.get(key), True) for key in required):
        return False
    for key in ("name", "email", "resume_text"):
        if key in values and not text(values[key], key != "resume_text"):
            return False
    return "open_to_roles" not in values or type(values["open_to_roles"]) is bool


def order_items(values):
    if values is None or type(values.get("items")) is not list or not values["items"]:
        return None
    cleaned = []
    for entry in values["items"]:
        if type(entry) is not dict or not text(entry.get("document"), True):
            return None
        quantity = entry.get("quantity")
        if type(quantity) is not int or quantity < 1:
            return None
        cleaned.append({"document": entry["document"], "quantity": quantity})
    return cleaned


@app.post("/applications")
async def register(request: Request, x_user_id: str | None = Header(None)):
    if not text(x_user_id, True):
        return problem(400, "X-User-Id is required")
    values = await payload(request)
    if values is None or not application_is_valid(values, True):
        return problem(400, "Invalid application")
    number = app.state.next_record_id
    app.state.next_record_id = number + 1
    entry = dict(
        id=number,
        owner_user_id=x_user_id,
        name=values["name"],
        email=values["email"],
        open_to_roles=values.get("open_to_roles", False),
        resume_text=values.get("resume_text", ""),
        stage="draft",
    )
    app.state.records[number] = entry
    logger.info("created application %s", number)
    return JSONResponse({"id": number}, status_code=201)


@app.get("/applications/{application_id}")
async def detail(application_id: int, x_user_id: str | None = Header(None)):
    entry = find(application_id, x_user_id)
    return dict(entry) if entry is not None else problem(404, "Application not found")


@app.put("/applications/{application_id}")
async def edit(application_id: int, request: Request, x_user_id: str | None = Header(None)):
    entry = find(application_id, x_user_id)
    if entry is None:
        return problem(404, "Application not found")
    values = await payload(request)
    if values is None:
        return problem(400, "Invalid update")
    if "stage" in values and values["stage"] not in ("draft", "submitted"):
        return problem(400, "stage must be one of: draft, submitted")
    if not application_is_valid(values, False):
        return problem(400, "Invalid update")
    allowed = {"name", "email", "open_to_roles", "resume_text", "stage"}
    entry.update({key: value for key, value in values.items() if key in allowed})
    logger.info("edited application %s", application_id)
    return dict(entry)


@app.post("/applications/{application_id}/print-orders")
async def print_order(application_id: int, request: Request, x_user_id: str | None = Header(None)):
    entry = find(application_id, x_user_id)
    if entry is None:
        return problem(404, "Application not found")
    items = order_items(await payload(request))
    if items is None:
        return problem(400, "Invalid print order")
    if entry["stage"] != "draft":
        return problem(400, "Application is not in draft")
    number = app.state.next_order_id
    app.state.next_order_id = number + 1
    saved = dict(
        id=number,
        application_id=application_id,
        items=items,
        total_copies=sum(line["quantity"] for line in items),
    )
    app.state.orders[number] = saved
    integrations.send_email(
        to=entry["email"],
        subject="Print order received",
        body="Print order #{} received".format(number),
    )
    logger.info("created print order %s", number)
    return JSONResponse(saved, status_code=201)


@app.get("/applications/{application_id}/my-data")
async def account_data(application_id: int, x_user_id: str | None = Header(None)):
    entry = find(application_id, x_user_id)
    if entry is None:
        return problem(404, "Application not found")
    matching = [
        dict(saved)
        for saved in app.state.orders.values()
        if saved["application_id"] == application_id
    ]
    destinations = ["email"] if matching else []
    return {
        "application": dict(entry),
        "print_orders": matching,
        "destinations": destinations,
    }
