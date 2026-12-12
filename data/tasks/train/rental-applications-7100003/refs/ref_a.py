import logging
from typing import Any

from fastapi import Body, FastAPI, Header
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
records = {}
services = {}
next_record = 1
next_service = 1
RATES = {"parking": 80, "storage": 30}
EDITABLE = {
    "name", "income", "application_type",
    "prior_addresses", "available_for_viewings",
}


def fail(status, message):
    return JSONResponse(status_code=status, content={"detail": message})


def user_id(value):
    return value if isinstance(value, str) and value.strip() else None


def validate_fields(body, creating=False):
    if not isinstance(body, dict):
        return fail(400, "invalid input")
    if creating and not {"name", "income", "application_type"} <= body.keys():
        return fail(400, "missing field")
    if not set(body) <= EDITABLE:
        return fail(400, "invalid field")
    if "name" in body and (not isinstance(body["name"], str)
                           or not body["name"].strip()):
        return fail(400, "invalid name")
    if "income" in body and (type(body["income"]) is not int
                             or body["income"] < 0):
        return fail(400, "invalid income")
    if "application_type" in body:
        if not isinstance(body["application_type"], str):
            return fail(400, "invalid application_type")
        if body["application_type"] not in ("standard", "corporate"):
            return fail(422, "invalid application_type")
    if "prior_addresses" in body and (
        not isinstance(body["prior_addresses"], list)
        or any(not isinstance(x, str) for x in body["prior_addresses"])
    ):
        return fail(400, "invalid prior_addresses")
    if "available_for_viewings" in body and type(body["available_for_viewings"]) is not bool:
        return fail(400, "invalid available_for_viewings")
    return None


def owned(record_id, owner):
    record = records.get(record_id)
    if record is None or record["owner_id"] != owner:
        return None
    return record


def validate_items(body):
    if not isinstance(body, dict) or set(body) != {"items"}:
        return False
    items = body["items"]
    if not isinstance(items, list) or not items:
        return False
    return all(
        isinstance(item, dict)
        and set(item) == {"code", "quantity"}
        and isinstance(item["code"], str)
        and item["code"] in RATES
        and type(item["quantity"]) is int
        and item["quantity"] > 0
        for item in items
    )


@app.post("/applications")
def create(body: Any = Body(default=None), x_user_id: str | None = Header(default=None)):
    global next_record
    owner = user_id(x_user_id)
    if owner is None:
        return fail(400, "missing user")
    issue = validate_fields(body, creating=True)
    if issue is not None:
        return issue
    record_id = next_record
    next_record += 1
    records[record_id] = {
        "id": record_id,
        "owner_id": owner,
        "name": body["name"],
        "income": body["income"],
        "application_type": body["application_type"],
        "prior_addresses": list(body.get("prior_addresses", [])),
        "available_for_viewings": body.get("available_for_viewings", True),
        "stage": "draft",
    }
    logger.info("application created id=%s", record_id)
    return {"id": record_id}


@app.get("/applications/{id}")
def detail(id: int, x_user_id: str | None = Header(default=None)):
    record = owned(id, x_user_id)
    if record is None:
        return fail(404, "application not found")
    logger.info("application viewed id=%s", id)
    return dict(record)


@app.patch("/applications/{id}")
def update(id: int, body: Any = Body(default=None),
           x_user_id: str | None = Header(default=None)):
    record = owned(id, x_user_id)
    if record is None:
        return fail(404, "application not found")
    if record["stage"] == "closed":
        return fail(409, "application closed")
    issue = validate_fields(body)
    if issue is not None:
        return issue
    changes = dict(body)
    if "prior_addresses" in changes:
        changes["prior_addresses"] = list(changes["prior_addresses"])
    record.update(changes)
    logger.info("application updated id=%s", id)
    return dict(record)


@app.post("/applications/{id}/services")
def add_services(id: int, body: Any = Body(default=None),
                 x_user_id: str | None = Header(default=None)):
    global next_service
    record = owned(id, x_user_id)
    if record is None:
        return fail(404, "application not found")
    if record["stage"] == "closed":
        return fail(409, "application closed")
    if not validate_items(body):
        return fail(400, "invalid items")
    service_id = next_service
    next_service += 1
    items = [dict(item) for item in body["items"]]
    child = {
        "id": service_id,
        "application_id": id,
        "items": items,
        "total": sum(RATES[item["code"]] * item["quantity"] for item in items),
    }
    services[service_id] = child
    logger.info("services added application_id=%s service_id=%s", id, service_id)
    return dict(child)


@app.post("/admin/applications/{id}/close")
def close(id: int):
    record = records.get(id)
    if record is None:
        return fail(404, "application not found")
    if record["stage"] == "closed":
        return fail(409, "application closed")
    record["stage"] = "closed"
    logger.info("application closed id=%s", id)
    return {"id": id, "stage": "closed"}
