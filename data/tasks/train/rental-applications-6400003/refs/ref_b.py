import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
logger = logging.getLogger("app")
owner_index = {}
applications = {}
waiting = []
monthly_rows = []
paid_amounts = {}
sequence = 0


def new_number(prefix):
    global sequence
    sequence += 1
    return f"{prefix}-{sequence}"


def fail(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def identity(request):
    return request.headers.get("x-user-id") or ""


def current(request):
    return applications.get(owner_index.get(identity(request)))


async def object_body(request):
    try:
        body = await request.json()
        return body if type(body) is dict else None
    except (ValueError, UnicodeDecodeError):
        return None


def has_fields(body, types):
    if body is None:
        return False
    for field, expected in types.items():
        if field not in body:
            return False
        value = body[field]
        if expected == "int" and type(value) is not int:
            return False
        if expected == "str" and type(value) is not str:
            return False
        if expected == "addresses" and (
            type(value) is not list or any(type(part) is not str for part in value)
        ):
            return False
    return True


@app.post("/me/application")
async def register(request: Request):
    who = identity(request)
    if not who:
        return fail(400, "missing user")
    body = await object_body(request)
    required = {
        "name": "str", "email": "str", "phone": "str", "income": "int",
        "prior_addresses": "addresses", "city": "str", "unit_type": "str",
    }
    if not has_fields(body, required):
        return fail(400, "invalid input")
    if body["unit_type"] not in {"studio", "one_bedroom"}:
        return fail(422, "invalid unit_type")
    if who in owner_index:
        return fail(400, "application already exists")

    aid = new_number("application")
    row = dict((field, body[field]) for field in required)
    row["prior_addresses"] = list(row["prior_addresses"])
    row["application_id"] = aid
    applications[aid] = row
    owner_index[who] = aid
    paid_amounts[aid] = 0
    monthly_rows.append({
        "application_id": aid, "name": row["name"],
        "income": row["income"], "prior_addresses": list(row["prior_addresses"]),
        "total_paid": 0,
    })
    logger.info("registered application %s", aid)
    return JSONResponse(status_code=201, content={"application_id": aid})


@app.get("/me/application")
def application_detail(request: Request):
    if not identity(request):
        return fail(400, "missing user")
    row = current(request)
    if row is None:
        return fail(404, "application not found")
    return {
        "name": row["name"], "city": row["city"],
        "unit_type": row["unit_type"],
        "total_paid": paid_amounts[row["application_id"]],
    }


@app.post("/me/payments")
async def payment(request: Request):
    if not identity(request):
        return fail(400, "missing user")
    body = await object_body(request)
    if not has_fields(body, {"amount": "int"}):
        return fail(400, "invalid input")
    if body["amount"] <= 0:
        return fail(400, "invalid amount")
    row = current(request)
    if row is None:
        return fail(404, "application not found")
    aid = row["application_id"]
    paid_amounts[aid] += body["amount"]
    for exported in monthly_rows:
        if exported["application_id"] == aid:
            exported["total_paid"] = paid_amounts[aid]
            break
    pid = new_number("payment")
    logger.info("recorded payment %s", pid)
    return JSONResponse(status_code=201, content={"payment_id": pid})


@app.post("/me/waitlist")
async def waitlist_signup(request: Request):
    if not identity(request):
        return fail(400, "missing user")
    body = await object_body(request)
    if not has_fields(body, {"preferred_city": "str"}):
        return fail(400, "invalid input")
    row = current(request)
    if row is None:
        return fail(404, "application not found")
    aid = row["application_id"]
    if any(item["application_id"] == aid for item in waiting):
        return fail(400, "already on waitlist")
    wid = new_number("waitlist")
    waiting.append({
        "application_id": aid, "waitlist_id": wid,
        "name": row["name"], "email": row["email"],
        "preferred_city": body["preferred_city"],
    })
    logger.info("joined waitlist %s", wid)
    return JSONResponse(status_code=201, content={"waitlist_id": wid})


@app.get("/admin/applications/search")
def search_applications(request: Request):
    city = request.query_params.get("city")
    if city is None:
        return fail(400, "missing city")
    return {"results": [
        {
            "application_id": row["application_id"], "name": row["name"],
            "city": row["city"], "unit_type": row["unit_type"],
        }
        for row in applications.values() if row["city"] == city
    ]}


@app.get("/admin/waitlist")
def waiting_entries():
    return {"entries": [
        {key: entry[key] for key in
         ("waitlist_id", "name", "email", "preferred_city")}
        for entry in waiting
    ]}


@app.get("/admin/monthly-export")
def monthly_export():
    return {"rows": [
        {
            "application_id": row["application_id"], "name": row["name"],
            "income": row["income"],
            "prior_addresses": list(row["prior_addresses"]),
            "total_paid": row["total_paid"],
        }
        for row in monthly_rows
    ]}


@app.get("/admin/paid-totals")
def paid_totals():
    return {"totals": [
        {"application_id": aid, "total_paid": amount}
        for aid, amount in paid_amounts.items()
    ]}


@app.post("/me/close-account")
def close(request: Request):
    who = identity(request)
    if not who:
        return fail(400, "missing user")
    aid = owner_index.pop(who, None)
    if aid is None:
        return fail(404, "application not found")
    applications.pop(aid)
    waiting[:] = [entry for entry in waiting if entry["application_id"] != aid]
    monthly_rows[:] = [
        row for row in monthly_rows if row["application_id"] != aid
    ]
    logger.info("closed application %s", aid)
    return Response(status_code=204)
