import itertools
import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse


app = FastAPI()
logger = logging.getLogger("app")
numbers = itertools.count(1)
store = {}
RESULT_FIELDS = (
    "patient_id",
    "test_name",
    "result_value",
    "ordering_physician",
    "specimen_note",
)
CHANGE_FIELDS = ("result_value", "specimen_note")


def require_user(value):
    if value is None or value == "":
        raise HTTPException(401, "Authentication required")
    return value


async def fields_from(request, expected):
    try:
        data = await request.json()
    except (ValueError, UnicodeError):
        raise HTTPException(400, "Invalid request")
    if not isinstance(data, dict) or any(
        name not in data or not isinstance(data[name], str) for name in expected
    ):
        raise HTTPException(400, "Invalid request")
    return {name: data[name] for name in expected}


def locate(number, user):
    try:
        key = int(number)
    except ValueError:
        raise HTTPException(404, "Result not found")
    saved = store.get(key)
    if saved is None or saved[0] != user:
        raise HTTPException(404, "Result not found")
    return key, saved[1]


def display(key, values):
    return {"result_id": key, **values.copy()}


@app.post("/results", status_code=201)
async def create_result(
    request: Request, x_user_id: str | None = Header(default=None)
):
    user = require_user(x_user_id)
    values = await fields_from(request, RESULT_FIELDS)
    number = next(numbers)
    store[number] = (user, values)
    logger.info("result create id=%d", number)
    return display(number, values)


@app.get("/results")
def list_results(x_user_id: str | None = Header(default=None)):
    user = require_user(x_user_id)
    logger.info("result list")
    return {
        "results": [
            display(key, values)
            for key, (owner, values) in store.items()
            if owner == user
        ]
    }


@app.get("/results/{result_id}")
def read_result(result_id: str, x_user_id: str | None = Header(default=None)):
    key, values = locate(result_id, require_user(x_user_id))
    logger.info("result read id=%d", key)
    return display(key, values)


@app.patch("/results/{result_id}")
async def update_result(
    result_id: str,
    request: Request,
    x_user_id: str | None = Header(default=None),
):
    user = require_user(x_user_id)
    key, values = locate(result_id, user)
    changes = await fields_from(request, CHANGE_FIELDS)
    values.update(changes)
    logger.info("result update id=%d", key)
    return display(key, values)
