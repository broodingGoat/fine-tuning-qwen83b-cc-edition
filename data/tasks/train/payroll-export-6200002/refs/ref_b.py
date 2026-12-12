import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
people = {}
queue = {}
runs = {}
history = {}
sequence = {"account": 0, "queue": 0, "run": 0}


def response(code, value):
    return JSONResponse(status_code=code, content=value)


def failure(code, text="not found"):
    return response(code, {"error": text})


def number(kind):
    sequence[kind] += 1
    return sequence[kind]


async def parse(request, schema):
    try:
        value = await request.json()
        if not isinstance(value, dict):
            return None
        for field, expected in schema.items():
            if field not in value or type(value[field]) is not expected:
                return None
        return value
    except (ValueError, TypeError):
        return None


def owner(request):
    return request.headers.get("X-User-Id")


def account(request):
    return people.get(owner(request))


def basic(person):
    return {
        "employee_id": person["employee_id"], "salary": person["salary"],
        "tax_id": person["tax_id"], "contact_email": person["contact_email"],
    }


@app.post("/me")
async def sign_up(request: Request):
    values = await parse(request, {
        "employee_id": str, "salary": int, "tax_id": str,
        "contact_email": str, "pay_cycle": str,
    })
    if not owner(request) or values is None:
        return failure(400, "invalid input")
    if values["pay_cycle"] not in {"weekly", "monthly"}:
        return failure(422, "invalid pay_cycle")
    if owner(request) in people:
        return failure(409, "account exists")
    key = number("account")
    people[owner(request)] = {"account_id": key, **{
        field: values[field] for field in (
            "employee_id", "salary", "tax_id", "contact_email", "pay_cycle"
        )
    }}
    history[key] = 0
    logger.info("account created")
    return response(201, {"account_id": key})


@app.get("/me")
def show_me(request: Request):
    person = account(request)
    if person is None:
        return failure(404)
    return response(200, {**person, "past_runs": history[person["account_id"]]})


@app.post("/me/waitlist")
async def enqueue(request: Request):
    values = await parse(request, {"note": str})
    if values is None:
        return failure(400, "invalid input")
    person = account(request)
    if person is None:
        return failure(404)
    key = person["account_id"]
    if key in queue:
        return failure(409, "already waiting")
    queue[key] = {
        "waitlist_id": number("queue"), **basic(person), "note": values["note"]
    }
    logger.info("waitlist entry created")
    return response(201, {"waitlist_id": queue[key]["waitlist_id"]})


@app.get("/admin/waitlist")
def queue_list():
    return response(200, {"rows": list(queue.values())})


@app.get("/admin/waitlist/search")
def queue_search(request: Request):
    term = request.query_params.get("employee_id")
    if term is None:
        return failure(400, "invalid input")
    return response(200, {"rows": [
        row for row in queue.values() if row["employee_id"] == term
    ]})


@app.post("/admin/exports")
async def add_run(request: Request):
    values = await parse(request, {"account_id": int, "month": str, "memo": str})
    if values is None:
        return failure(400, "invalid input")
    key = values["account_id"]
    person = next((p for p in people.values() if p["account_id"] == key), None)
    if person is None:
        return failure(404)
    if key not in queue or (key, values["month"]) in runs:
        return failure(409, "run unavailable")
    run = {
        "export_id": number("run"), "account_id": key,
        **basic(person), "memo": values["memo"],
    }
    runs[key, values["month"]] = run
    history[key] += 1
    logger.info("payroll run created")
    return response(201, {"export_id": run["export_id"]})


@app.get("/admin/exports/{month}")
def export_month(month: str):
    rows = [run for (_, run_month), run in runs.items() if run_month == month]
    if not rows:
        return failure(404)
    return response(200, {"rows": rows})


@app.get("/admin/summary/{account_id}")
def run_count(account_id: int):
    if account_id not in history:
        return failure(404)
    return response(200, {"account_id": account_id, "past_runs": history[account_id]})


@app.delete("/me")
def close_me(request: Request):
    person = account(request)
    if person is None:
        return failure(404)
    key = person["account_id"]
    people.pop(owner(request))
    queue.pop(key, None)
    for run_key in list(runs):
        if run_key[0] == key:
            del runs[run_key]
    logger.info("account closed")
    return response(200, {"deleted": True})
