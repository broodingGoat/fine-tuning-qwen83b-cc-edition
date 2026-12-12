import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
app.state.records = {}
app.state.orders = {}
app.state.next_record_id = 1
app.state.next_order_id = 1
log = logging.getLogger("app")


def fail(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body_dict(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def valid_string(value, nonempty=False):
    return isinstance(value, str) and (not nonempty or bool(value.strip()))


def owner_record(application_id, user):
    record = app.state.records.get(application_id)
    if record is None or record["owner_user_id"] != user:
        return None
    return record


def identify(user):
    return valid_string(user, nonempty=True)


@app.post("/applications")
async def create_application(request: Request, x_user_id: str | None = Header(default=None)):
    if not identify(x_user_id):
        return fail(400, "X-User-Id is required")
    data = await body_dict(request)
    if data is None or not valid_string(data.get("name"), True) or not valid_string(data.get("email"), True):
        return fail(400, "Invalid application")
    if not isinstance(data.get("open_to_roles", False), bool) or not valid_string(data.get("resume_text", "")):
        return fail(400, "Invalid application")
    number = app.state.next_record_id
    app.state.next_record_id += 1
    app.state.records[number] = {
        "id": number,
        "owner_user_id": x_user_id,
        "name": data["name"],
        "email": data["email"],
        "open_to_roles": data.get("open_to_roles", False),
        "resume_text": data.get("resume_text", ""),
        "stage": "draft",
    }
    log.info("application_created id=%s", number)
    return JSONResponse(status_code=201, content={"id": number})


@app.get("/applications/{application_id}")
async def get_application(application_id: int, x_user_id: str | None = Header(default=None)):
    record = owner_record(application_id, x_user_id)
    if record is None:
        return fail(404, "Application not found")
    return dict(record)


@app.put("/applications/{application_id}")
async def update_application(application_id: int, request: Request, x_user_id: str | None = Header(default=None)):
    record = owner_record(application_id, x_user_id)
    if record is None:
        return fail(404, "Application not found")
    data = await body_dict(request)
    if data is None:
        return fail(400, "Invalid update")
    if "stage" in data and data["stage"] not in ("draft", "submitted"):
        return fail(400, "stage must be one of: draft, submitted")
    for key in ("name", "email", "resume_text"):
        if key in data and not valid_string(data[key], key != "resume_text"):
            return fail(400, "Invalid update")
    if "open_to_roles" in data and not isinstance(data["open_to_roles"], bool):
        return fail(400, "Invalid update")
    record.update({
        key: data[key]
        for key in ("name", "email", "open_to_roles", "resume_text", "stage")
        if key in data
    })
    log.info("application_updated id=%s", application_id)
    return dict(record)


@app.post("/applications/{application_id}/print-orders")
async def create_print_order(application_id: int, request: Request, x_user_id: str | None = Header(default=None)):
    record = owner_record(application_id, x_user_id)
    if record is None:
        return fail(404, "Application not found")
    data = await body_dict(request)
    if data is None or not isinstance(data.get("items"), list) or not data["items"]:
        return fail(400, "Invalid print order")
    items = data["items"]
    if any(
        not isinstance(item, dict)
        or not valid_string(item.get("document"), True)
        or type(item.get("quantity")) is not int
        or item["quantity"] <= 0
        for item in items
    ):
        return fail(400, "Invalid print order")
    if record["stage"] != "draft":
        return fail(400, f"Application for {record['email']} is not in draft")
    number = app.state.next_order_id
    app.state.next_order_id += 1
    order = {
        "id": number,
        "application_id": application_id,
        "items": [{"document": item["document"], "quantity": item["quantity"]} for item in items],
        "total_copies": sum(item["quantity"] for item in items),
    }
    app.state.orders[number] = order
    integrations.send_email(record["email"], "Print order received", f"Print order #{number} received")
    log.info("print_order_created id=%s application_id=%s", number, application_id)
    return JSONResponse(status_code=201, content=order)


@app.get("/applications/{application_id}/my-data")
async def my_data(application_id: int, x_user_id: str | None = Header(default=None)):
    record = owner_record(application_id, x_user_id)
    if record is None:
        return fail(404, "Application not found")
    orders = [dict(order) for order in app.state.orders.values() if order["application_id"] == application_id]
    return {
        "application": dict(record),
        "print_orders": orders,
        "destinations": ["email"] if orders else [],
    }
