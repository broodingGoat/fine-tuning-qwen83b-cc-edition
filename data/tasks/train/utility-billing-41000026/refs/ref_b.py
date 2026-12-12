import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")


class Store:
    def __init__(self):
        self.by_user = {}
        self.next_id = 1

    def add(self, user, details):
        record = dict(details)
        record["id"] = self.next_id
        self.next_id += 1
        record["confirmed"] = False
        self.by_user[user] = record
        return record


store = Store()
SIGNUP = (
    ("holder_name", str), ("email", str), ("service_phone", str),
    ("street_address", str), ("city", str), ("meter_number", str),
    ("meter_type", str), ("usage_kwh", int),
)


def failure(status, reason):
    return JSONResponse({"error": reason}, status_code=status)


async def payload(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeError):
        return {}
    return result if type(result) is dict else {}


def checked(data, requirements):
    return all(type(data.get(key)) is kind for key, kind in requirements)


def account(request):
    return store.by_user.get(request.headers.get("X-User-Id"))


@app.post("/signup")
async def create(request: Request):
    data = await payload(request)
    if not checked(data, SIGNUP):
        return failure(400, "Invalid signup fields")
    if "share_partner" in data and type(data["share_partner"]) is not bool:
        return failure(400, "Invalid share_partner")
    if data["meter_type"] not in ("water", "electric"):
        return failure(400, "meter_type must be one of: water, electric")
    user = request.headers.get("X-User-Id")
    if not user:
        return failure(400, "Missing caller")
    if user in store.by_user:
        return failure(400, "Account already exists")
    details = {key: data[key] for key, _ in SIGNUP}
    details["share_partner"] = data.get("share_partner", False)
    created = store.add(user, details)
    logger.info("created account %d", created["id"])
    return JSONResponse({"id": created["id"]}, status_code=201)


@app.patch("/me")
async def preference(request: Request):
    record = account(request)
    if record is None:
        return failure(404, "Account not found")
    data = await payload(request)
    if not checked(data, (("share_partner", bool),)):
        return failure(400, "Invalid share_partner")
    record["share_partner"] = data["share_partner"]
    logger.info("updated choice for account %d", record["id"])
    return {"share_partner": record["share_partner"]}


@app.post("/me/confirm")
async def reading(request: Request):
    record = account(request)
    if record is None:
        return failure(404, "Account not found")
    data = await payload(request)
    if not checked(data, (("reading_kwh", int),)):
        return failure(400, "Invalid reading_kwh")
    if record["confirmed"]:
        return failure(400, "Reading already confirmed")
    record["confirmed"] = True
    integrations.send_email(record["email"], "Reading confirmed", "Your reading was confirmed.")
    logger.info("confirmed reading for account %d", record["id"])
    return {"status": "confirmed"}


@app.post("/admin/offers-run")
async def run(request: Request):
    data = await payload(request)
    if not checked(data, (("cycle", str),)):
        return failure(400, "Invalid cycle")
    totals = {"recorded": 0, "shared": 0}
    for record in tuple(store.by_user.values()):
        if record["share_partner"] is not True:
            continue
        integrations.track(
            "offers_run", {"id": record["id"], "usage_kwh": record["usage_kwh"]}
        )
        totals["recorded"] += 1
        integrations.share_with_partner(
            "energy_savings",
            {"holder_name": record["holder_name"], "city": record["city"]},
        )
        totals["shared"] += 1
    logger.info("offers run completed recorded=%d shared=%d", totals["recorded"], totals["shared"])
    return totals
