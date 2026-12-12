import itertools
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
forms = {}
numbers = itertools.count(1)

REQUIRED_CREATE = (
    "full_name",
    "ssn",
    "bank_account",
    "street_address",
    "city",
    "emergency_contact_phone",
)
STATUSES = ("draft", "submitted")


class FormError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(FormError)
async def form_error_handler(request, exc):
    return JSONResponse(status_code=exc.status, content={"error": exc.message})


def employee(request):
    user = request.headers.get("X-User-Id")
    if not user:
        raise FormError(400, "X-User-Id is required")
    return user


async def fields(request, required, optional=()):
    try:
        data = await request.json()
    except (ValueError, UnicodeError):
        raise FormError(422, "Invalid JSON input")
    if not isinstance(data, dict):
        raise FormError(422, "Invalid JSON input")
    for key in (*required, *optional):
        if key in required and key not in data:
            raise FormError(422, "Invalid form fields")
        if key in data and not isinstance(data[key], str):
            raise FormError(422, "Invalid form fields")
    return data


def valid_status(data):
    if "status" in data and data["status"] not in STATUSES:
        raise FormError(400, "status must be one of: draft, submitted")


def owned_form(ident, user):
    record = forms.get(ident)
    if record is None or record["owner"] != user:
        raise FormError(404, "Form not found")
    return record


@app.post("/forms", status_code=201)
async def create_form(request: Request):
    user = employee(request)
    data = await fields(request, REQUIRED_CREATE, ("status",))
    valid_status(data)
    ident = next(numbers)
    forms[ident] = {
        "owner": user,
        **{key: data[key] for key in REQUIRED_CREATE},
        "status": data.get("status", "draft"),
    }
    logger.info("form_created id=%s", ident)
    return {"form_id": ident}


@app.get("/forms/{form_id}")
async def read_form(form_id: int, request: Request):
    user = employee(request)
    record = owned_form(form_id, user)
    logger.info("form_read id=%s", form_id)
    return {
        "form_id": form_id,
        "full_name": record["full_name"],
        "city": record["city"],
        "status": record["status"],
    }


@app.patch("/forms/{form_id}")
async def change_form(form_id: int, request: Request):
    user = employee(request)
    data = await fields(request, ("city",), ("status",))
    valid_status(data)
    record = owned_form(form_id, user)
    if record["status"] == "submitted":
        raise FormError(400, "Submitted forms cannot be changed")
    record["city"] = data["city"]
    record["status"] = data.get("status", record["status"])
    logger.info("form_changed id=%s", form_id)
    return {"form_id": form_id, "city": record["city"], "status": record["status"]}
