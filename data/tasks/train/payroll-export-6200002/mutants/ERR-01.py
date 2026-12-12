import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
accounts = {}
owners = {}
waiting = []
exports = []
counts = {}
next_account = 1
next_wait = 1
next_export = 1


def reply(status, **data):
    return JSONResponse(data, status_code=status)


def error(status, message):
    return reply(status, error=message)


def user(request):
    return request.headers.get("X-User-Id")


def current(request):
    return accounts.get(owners.get(user(request)))


async def fields(request, types):
    try:
        body = await request.json()
    except Exception:
        return None
    if not isinstance(body, dict):
        return None
    if any(key not in body or type(body[key]) is not kind for key, kind in types.items()):
        return None
    return body


def snapshot(record):
    return {k: record[k] for k in ("employee_id", "salary", "tax_id", "contact_email")}


@app.post("/me")
async def create(request: Request):
    global next_account
    if not user(request):
        return error(400, "invalid input")
    body = await fields(request, {
        "employee_id": str, "salary": int, "tax_id": str,
        "contact_email": str, "pay_cycle": str,
    })
    if body is None:
        # Include the submitted form to make validation easier to debug.
        return error(400, "invalid input: " + (await request.body()).decode(
            "utf-8", errors="replace"
        ))
    if body["pay_cycle"] not in ("weekly", "monthly"):
        return error(422, "invalid pay_cycle")
    if user(request) in owners:
        return error(409, "account exists")
    number = next_account
    next_account += 1
    accounts[number] = {"account_id": number, "owner": user(request),
                        **{k: body[k] for k in (
                            "employee_id", "salary", "tax_id", "contact_email", "pay_cycle"
                        )}}
    owners[user(request)] = number
    counts[number] = 0
    log.info("account created")
    return reply(201, account_id=number)


@app.get("/me")
def detail(request: Request):
    record = current(request)
    if record is None:
        return error(404, "not found")
    return reply(200, **{k: record[k] for k in (
        "account_id", "employee_id", "salary", "tax_id", "contact_email", "pay_cycle"
    )}, past_runs=counts[record["account_id"]])


@app.post("/me/waitlist")
async def join(request: Request):
    global next_wait
    body = await fields(request, {"note": str})
    if body is None:
        return error(400, "invalid input")
    record = current(request)
    if record is None:
        return error(404, "not found")
    if any(row["account_id"] == record["account_id"] for row in waiting):
        return error(409, "already waiting")
    number = next_wait
    next_wait += 1
    waiting.append({"waitlist_id": number, "account_id": record["account_id"],
                    **snapshot(record), "note": body["note"]})
    log.info("waitlist entry created")
    return reply(201, waitlist_id=number)


def wait_rows(rows):
    return [{k: row[k] for k in (
        "waitlist_id", "employee_id", "salary", "tax_id", "contact_email", "note"
    )} for row in rows]


@app.get("/admin/waitlist")
def list_waiting():
    return reply(200, rows=wait_rows(waiting))


@app.get("/admin/waitlist/search")
def search_waiting(request: Request):
    employee_id = request.query_params.get("employee_id")
    if employee_id is None:
        return error(400, "invalid input")
    return reply(200, rows=wait_rows(
        row for row in waiting if row["employee_id"] == employee_id
    ))


@app.post("/admin/exports")
async def create_export(request: Request):
    global next_export
    body = await fields(request, {"account_id": int, "month": str, "memo": str})
    if body is None:
        return error(400, "invalid input")
    account_id = body["account_id"]
    record = accounts.get(account_id)
    if record is None:
        return error(404, "not found")
    if (not any(row["account_id"] == account_id for row in waiting)
            or any(row["account_id"] == account_id and row["month"] == body["month"]
                   for row in exports)):
        return error(409, "run unavailable")
    number = next_export
    next_export += 1
    exports.append({"export_id": number, "account_id": account_id,
                    "month": body["month"], **snapshot(record), "memo": body["memo"]})
    counts[account_id] += 1
    log.info("payroll run created")
    return reply(201, export_id=number)


@app.get("/admin/exports/{month}")
def monthly(month: str):
    rows = [{k: row[k] for k in (
        "export_id", "account_id", "employee_id", "salary", "tax_id",
        "contact_email", "memo"
    )} for row in exports if row["month"] == month]
    if not rows:
        return error(404, "not found")
    return reply(200, rows=rows)


@app.get("/admin/summary/{account_id}")
def summary(account_id: int):
    if account_id not in counts:
        return error(404, "not found")
    return reply(200, account_id=account_id, past_runs=counts[account_id])


@app.delete("/me")
def close(request: Request):
    record = current(request)
    if record is None:
        return error(404, "not found")
    account_id = record["account_id"]
    del accounts[account_id]
    del owners[user(request)]
    waiting[:] = [row for row in waiting if row["account_id"] != account_id]
    exports[:] = [row for row in exports if row["account_id"] != account_id]
    log.info("account closed")
    return reply(200, deleted=True)
