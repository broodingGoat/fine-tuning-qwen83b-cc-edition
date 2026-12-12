import logging
from typing import Any

from fastapi import Body, FastAPI, Header
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
PRICES = {"parking": 80, "storage": 30}
FIELDS = ("name", "income", "application_type",
          "prior_addresses", "available_for_viewings")


class Memory:
    def __init__(self):
        self.applications = {}
        self.addons = {}
        self.application_sequence = 0
        self.addon_sequence = 0

    def new_application(self, values):
        self.application_sequence += 1
        number = self.application_sequence
        self.applications[number] = {"id": number, **values}
        return number

    def new_addon(self, application_id, items):
        self.addon_sequence += 1
        number = self.addon_sequence
        entry = {
            "id": number,
            "application_id": application_id,
            "items": [dict(item) for item in items],
            "total": sum(PRICES[item["code"]] * item["quantity"] for item in items),
        }
        self.addons[number] = entry
        return dict(entry)


db = Memory()


def problem(code, text):
    return JSONResponse({"detail": text}, status_code=code)


def check_application(payload, required):
    if not isinstance(payload, dict):
        return problem(400, "invalid input")
    if required and any(field not in payload for field in FIELDS[:3]):
        return problem(400, "missing field")
    if any(field not in FIELDS for field in payload):
        return problem(400, "invalid field")
    for field, value in payload.items():
        if field == "name" and (not isinstance(value, str) or not value.strip()):
            return problem(400, "invalid name")
        if field == "income" and (type(value) is not int or value < 0):
            return problem(400, "invalid income")
        if field == "application_type":
            if not isinstance(value, str):
                return problem(400, "invalid application_type")
            if value not in {"standard", "corporate"}:
                return problem(422, "invalid application_type")
        if field == "prior_addresses" and (
            type(value) is not list or any(type(address) is not str for address in value)
        ):
            return problem(400, "invalid prior_addresses")
        if field == "available_for_viewings" and type(value) is not bool:
            return problem(400, "invalid available_for_viewings")
    return None


def check_addons(payload):
    if type(payload) is not dict or set(payload) != {"items"}:
        return problem(400, "invalid items")
    items = payload["items"]
    if type(items) is not list or not items:
        return problem(400, "invalid items")
    for entry in items:
        if type(entry) is not dict or set(entry) != {"code", "quantity"}:
            return problem(400, "invalid items")
        if type(entry["code"]) is not str or entry["code"] not in PRICES:
            return problem(400, "invalid items")
        if type(entry["quantity"]) is not int or entry["quantity"] <= 0:
            return problem(400, "invalid items")
    return None


def lookup(number, caller):
    entry = db.applications.get(number)
    if entry is None or entry["owner_id"] != caller:
        return None
    return entry


@app.post("/applications")
def create_application(payload: Any = Body(default=None),
                       x_user_id: str | None = Header(default=None)):
    if not isinstance(x_user_id, str) or not x_user_id.strip():
        return problem(400, "missing user")
    issue = check_application(payload, True)
    if issue is not None:
        return issue
    values = {
        "owner_id": x_user_id,
        "name": payload["name"],
        "income": payload["income"],
        "application_type": payload["application_type"],
        "prior_addresses": list(payload.get("prior_addresses", [])),
        "available_for_viewings": payload.get("available_for_viewings", True),
        "stage": "draft",
    }
    number = db.new_application(values)
    log.info("created application %s", number)
    return {"id": number}


@app.get("/applications/{id}")
def get_application(id: int, x_user_id: str | None = Header(default=None)):
    entry = lookup(id, x_user_id)
    if entry is None:
        return problem(404, "application not found")
    log.info("viewed application %s", id)
    return entry.copy()


@app.patch("/applications/{id}")
def change_application(id: int, payload: Any = Body(default=None),
                       x_user_id: str | None = Header(default=None)):
    entry = lookup(id, x_user_id)
    if entry is None:
        return problem(404, "application not found")
    if entry["stage"] != "draft":
        return problem(409, "application closed")
    issue = check_application(payload, False)
    if issue is not None:
        return issue
    changes = dict(payload)
    if "prior_addresses" in changes:
        changes["prior_addresses"] = list(changes["prior_addresses"])
    entry.update(changes)
    log.info("changed application %s", id)
    return entry.copy()


@app.post("/applications/{id}/services")
def create_services(id: int, payload: Any = Body(default=None),
                    x_user_id: str | None = Header(default=None)):
    entry = lookup(id, x_user_id)
    if entry is None:
        return problem(404, "application not found")
    if entry["stage"] != "draft":
        return problem(409, "application closed")
    issue = check_addons(payload)
    if issue is not None:
        return issue
    result = db.new_addon(id, payload["items"])
    log.info("added services to application %s", id)
    return result


@app.post("/admin/applications/{id}/close")
def close_application(id: int):
    entry = db.applications.get(id)
    if entry is None:
        return problem(404, "application not found")
    if entry["stage"] != "draft":
        return problem(409, "application closed")
    entry["stage"] = "closed"
    log.info("closed application %s", id)
    return {"id": id, "stage": "closed"}
