import logging
import re

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
accounts = {}
sessions = []
waitlist = []
retained = {}
next_id = 1
PERSON = ("name", "dob", "drug", "prescriber", "contact_email", "contact_phone")
ENTRY = ("id", "requested_month") + PERSON


def error(code, message):
    return JSONResponse(status_code=code, content={"detail": message})


def payload(data, fields):
    return isinstance(data, dict) and all(type(data.get(k)) is str for k in fields)


def month_ok(month):
    return isinstance(month, str) and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month) is not None


def caller(request):
    return request.headers.get("X-User-Id") or None


def current(request):
    key = caller(request)
    if not key:
        return None, error(400, "X-User-Id required")
    if key not in accounts:
        return None, error(404, "not found")
    return accounts[key], None


def fresh_id():
    global next_id
    result = next_id
    next_id += 1
    return result


async def json_body(request):
    try:
        return await request.json()
    except ValueError:
        return None


@app.post("/me/register")
async def register(request: Request):
    user = caller(request)
    if not user:
        return error(400, "X-User-Id required")
    data = await json_body(request)
    if not payload(data, PERSON + ("request_state",)):
        return error(400, "invalid fields")
    if data["request_state"] not in ("active", "paused"):
        return error(400, "request_state must be one of: active, paused")
    if user in accounts:
        return error(400, "account already exists")
    identifier = fresh_id()
    accounts[user] = {
        "id": identifier,
        **{k: data[k] for k in PERSON},
        "request_state": data["request_state"],
    }
    log.info("account registered id=%s", identifier)
    return JSONResponse(status_code=201, content={"id": identifier})


@app.get("/me")
def detail(request: Request):
    record, failure = current(request)
    return failure if failure else record.copy()


@app.post("/me/sessions")
async def add_session(request: Request):
    record, failure = current(request)
    if failure:
        return failure
    data = await json_body(request)
    if not payload(data, ("month",)) or not month_ok(data["month"]):
        return error(400, f"invalid month for {record['contact_email']}")
    if record["request_state"] == "paused":
        return error(400, "account is paused")
    identifier = fresh_id()
    sessions.append({
        "id": identifier,
        "owner": record["id"],
        "month": data["month"],
        **{k: record[k] for k in PERSON},
    })
    log.info("session completed id=%s", identifier)
    return JSONResponse(status_code=201, content={"id": identifier})


@app.get("/me/sessions")
def list_sessions(request: Request):
    record, failure = current(request)
    if failure:
        return failure
    return {
        "sessions": [
            {"id": s["id"], "month": s["month"]}
            for s in sessions if s["owner"] == record["id"]
        ]
    }


@app.post("/me/waitlist")
async def add_waitlist(request: Request):
    record, failure = current(request)
    if failure:
        return failure
    data = await json_body(request)
    if not payload(data, ("requested_month",)) or not month_ok(data["requested_month"]):
        return error(400, "invalid month")
    identifier = fresh_id()
    waitlist.append({
        "id": identifier,
        "owner": record["id"],
        "requested_month": data["requested_month"],
        **{k: record[k] for k in PERSON},
    })
    log.info("waitlist entry added id=%s", identifier)
    return JSONResponse(status_code=201, content={"id": identifier})


def public_entries(items):
    return {"entries": [{k: entry[k] for k in ENTRY} for entry in items]}


@app.get("/me/waitlist")
def own_waitlist(request: Request):
    record, failure = current(request)
    if failure:
        return failure
    return public_entries(e for e in waitlist if e["owner"] == record["id"])


@app.get("/admin/waitlist")
def all_waitlist():
    return public_entries(waitlist)


@app.get("/admin/waitlist/search")
def search_waitlist(request: Request):
    drug = request.query_params.get("drug")
    if drug is None:
        return error(400, "drug required")
    return public_entries(e for e in waitlist if e["drug"] == drug)


@app.get("/admin/monthly-export")
def export(request: Request):
    month = request.query_params.get("month")
    if not month_ok(month):
        return error(400, "invalid month")
    grouped = {}
    for session in sessions:
        if session["month"] == month:
            owner = session["owner"]
            if owner not in grouped:
                grouped[owner] = {
                    "completed_sessions": 0,
                    **{k: session[k] for k in PERSON},
                }
            grouped[owner]["completed_sessions"] += 1
    total = retained.get(month, 0)
    return {
        "month": month,
        "rows": list(grouped.values()),
        "retained_totals": [
            {"month": month, "completed_sessions": total}
        ] if total else [],
    }


@app.post("/me/close-account")
def close(request: Request):
    record, failure = current(request)
    if failure:
        return failure
    owner = record["id"]
    for session in sessions:
        if session["owner"] == owner:
            month = session["month"]
            retained[month] = retained.get(month, 0) + 1
    sessions[:] = [s for s in sessions if s["owner"] != owner]
    waitlist[:] = [e for e in waitlist if e["owner"] != owner]
    del accounts[caller(request)]
    log.info("account closed id=%s", owner)
    return {"deleted": True}
