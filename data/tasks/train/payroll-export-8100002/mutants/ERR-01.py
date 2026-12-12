import csv
import io
import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
accounts = {}
by_user = {}
mailing = {}
index = {}
next_id = 1
closed_paid = 0

FIELDS = (
    "employee_id", "salary", "tax_id", "payroll_email",
    "payroll_contact_phone", "pay_cycle", "total_paid", "export_status"
)
TEXT = {
    "employee_id", "tax_id", "payroll_email", "payroll_contact_phone",
    "pay_cycle", "export_status"
}
COLUMNS = ("id",) + FIELDS


def fail(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def own_account(header):
    return accounts.get(by_user.get(header))


def validate(value):
    if not isinstance(value, dict):
        return "invalid input"
    for name in FIELDS:
        if name not in value:
            return "invalid input"
        if name in TEXT and not isinstance(value[name], str):
            return "invalid input"
        if name not in TEXT and type(value[name]) is not int:
            return "invalid input"
    if value["pay_cycle"] not in ("weekly", "monthly"):
        return f"invalid pay_cycle: {value['pay_cycle']}"
    if value["export_status"] not in ("draft", "ready"):
        return f"invalid export_status: {value['export_status']}"
    return None


@app.post("/me/account")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    global next_id
    if not x_user_id:
        return fail(422, "invalid user")
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return fail(422, "invalid input")
    problem = validate(data)
    if problem:
        return fail(422, problem)
    if own_account(x_user_id) is not None:
        return fail(409, "account already exists")
    record_id = str(next_id)
    next_id += 1
    record = {"id": record_id, **{name: data[name] for name in FIELDS}}
    accounts[record_id] = record
    by_user[x_user_id] = record_id
    mailing[record_id] = {
        name: record[name] for name in
        ("id", "employee_id", "payroll_email", "payroll_contact_phone")
    }
    index[record_id] = {
        name: record[name] for name in
        ("id", "employee_id", "tax_id", "payroll_email",
         "payroll_contact_phone", "salary")
    }
    log.info("account created id=%s", record_id)
    return {"id": record_id}


@app.get("/me/account")
def mine(x_user_id: str | None = Header(default=None)):
    record = own_account(x_user_id)
    if record is None:
        return fail(404, "account not found")
    return record.copy()


@app.post("/me/close-account")
def close(x_user_id: str | None = Header(default=None)):
    global closed_paid
    record = own_account(x_user_id)
    if record is None:
        return fail(404, "account not found")
    if record["export_status"] != "ready":
        return fail(409, "account is not ready")
    record_id = record["id"]
    closed_paid += record["total_paid"]
    del accounts[record_id]
    del by_user[x_user_id]
    mailing.pop(record_id, None)
    index.pop(record_id, None)
    log.info("account closed id=%s", record_id)
    return {"deleted": True}


@app.get("/admin/accounts/{record_id}")
def account(record_id: str):
    record = accounts.get(record_id)
    if record is None:
        return fail(404, f"account not found: {record_id}")
    return record.copy()


@app.get("/admin/accounts")
def list_accounts():
    return {"accounts": [r.copy() for r in accounts.values()]}


@app.get("/admin/mailing-list")
def mailing_list():
    return {"entries": [r.copy() for r in mailing.values()]}


@app.get("/admin/search")
def search(q: str | None = None):
    if q is None:
        return fail(422, "invalid query")
    return {"results": [
        r.copy() for r in index.values()
        if any(q.lower() in str(r[name]).lower() for name in
               ("employee_id", "tax_id", "payroll_email",
                "payroll_contact_phone"))
    ]}


@app.get("/admin/export")
def export():
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=COLUMNS)
    writer.writeheader()
    writer.writerows(accounts.values())
    return {"csv": buffer.getvalue()}


@app.get("/admin/paid-totals")
def paid_totals():
    return {"total_paid": closed_paid + sum(
        record["total_paid"] for record in accounts.values()
    )}
