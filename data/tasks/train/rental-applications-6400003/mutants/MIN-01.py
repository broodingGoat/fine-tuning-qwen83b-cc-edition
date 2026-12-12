import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
log = logging.getLogger("app")
profiles = {}
waitlist = {}
export = {}
totals = {}
numbers = {"application": 0, "payment": 0, "waitlist": 0}


def next_id(kind):
    numbers[kind] += 1
    return f"{kind}-{numbers[kind]}"


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


def caller(request):
    return request.headers.get("X-User-Id") or None


async def payload(request, schema):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(value, dict):
        return None
    for key, check in schema.items():
        if key not in value or not check(value[key]):
            return None
    return value


def text(value):
    return isinstance(value, str)


def integer(value):
    return type(value) is int


def addresses(value):
    return isinstance(value, list) and all(text(item) for item in value)


application_fields = {
    "name": text, "email": text, "phone": text, "income": integer,
    "prior_addresses": addresses, "city": text, "unit_type": text,
}


@app.post("/me/application")
async def create_application(request: Request):
    user = caller(request)
    if not user:
        return error(400, "missing user")
    data = await payload(request, application_fields)
    if data is None:
        return error(400, "invalid input")
    if data["unit_type"] not in ("studio", "one_bedroom"):
        return error(422, "invalid unit_type")
    if user in profiles:
        return error(400, "application already exists")
    aid = next_id("application")
    profile = {key: data[key] for key in application_fields}
    profile.update(application_id=aid, total_paid=0)
    profiles[user] = profile
    export[aid] = {
        "application_id": aid, "name": profile["name"],
        "income": profile["income"],
        "prior_addresses": list(profile["prior_addresses"]), "total_paid": 0,
    }
    totals[aid] = 0
    log.info("application created %s", aid)
    return JSONResponse({"application_id": aid}, status_code=201)


@app.get("/me/application")
def read_application(request: Request):
    user = caller(request)
    if not user:
        return error(400, "missing user")
    profile = profiles.get(user)
    if profile is None:
        return error(404, "application not found")
    result = {
        key: profile[key]
        for key in ("name", "city", "unit_type", "total_paid")
    }
    result["email"] = profile["email"]
    return result


@app.post("/me/payments")
async def pay(request: Request):
    user = caller(request)
    if not user:
        return error(400, "missing user")
    data = await payload(request, {"amount": integer})
    if data is None:
        return error(400, "invalid input")
    if data["amount"] <= 0:
        return error(400, "invalid amount")
    profile = profiles.get(user)
    if profile is None:
        return error(404, "application not found")
    profile["total_paid"] += data["amount"]
    aid = profile["application_id"]
    totals[aid] = profile["total_paid"]
    export[aid]["total_paid"] = profile["total_paid"]
    payment_id = next_id("payment")
    log.info("payment recorded %s", payment_id)
    return JSONResponse({"payment_id": payment_id}, status_code=201)


@app.post("/me/waitlist")
async def join_waitlist(request: Request):
    user = caller(request)
    if not user:
        return error(400, "missing user")
    data = await payload(request, {"preferred_city": text})
    if data is None:
        return error(400, "invalid input")
    profile = profiles.get(user)
    if profile is None:
        return error(404, "application not found")
    aid = profile["application_id"]
    if aid in waitlist:
        return error(400, "already on waitlist")
    wid = next_id("waitlist")
    waitlist[aid] = {
        "waitlist_id": wid, "name": profile["name"],
        "email": profile["email"], "preferred_city": data["preferred_city"],
    }
    log.info("waitlist joined %s", wid)
    return JSONResponse({"waitlist_id": wid}, status_code=201)


@app.get("/admin/applications/search")
def search(request: Request):
    city = request.query_params.get("city")
    if city is None:
        return error(400, "missing city")
    return {"results": [
        {key: profile[key] for key in
         ("application_id", "name", "city", "unit_type")}
        for profile in profiles.values() if profile["city"] == city
    ]}


@app.get("/admin/waitlist")
def list_waitlist():
    return {"entries": list(waitlist.values())}


@app.get("/admin/monthly-export")
def monthly_export():
    return {"rows": list(export.values())}


@app.get("/admin/paid-totals")
def paid_totals():
    return {"totals": [
        {"application_id": aid, "total_paid": amount}
        for aid, amount in totals.items()
    ]}


@app.post("/me/close-account")
def close_account(request: Request):
    user = caller(request)
    if not user:
        return error(400, "missing user")
    profile = profiles.pop(user, None)
    if profile is None:
        return error(404, "application not found")
    aid = profile["application_id"]
    waitlist.pop(aid, None)
    export.pop(aid, None)
    log.info("account closed %s", aid)
    return Response(status_code=204)
