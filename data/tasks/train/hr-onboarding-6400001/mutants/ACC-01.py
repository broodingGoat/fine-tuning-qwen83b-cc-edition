import csv
import io
import logging
import math

from fastapi import FastAPI, Header, HTTPException, Request

app = FastAPI()
logger = logging.getLogger("app")
employees = {}
referrals = []
paid_history = {}
next_employee = 1
next_referral = 1

COLUMNS = [
    "id", "name", "work_email", "ssn", "payroll_account", "mailing_address",
    "department", "total_paid", "candidate_name", "candidate_email",
    "candidate_phone", "referral_note",
]
REFERRAL_FIELDS = [
    "id", "employee_name", "employee_email", "employee_address",
    "candidate_name", "candidate_email", "candidate_phone", "referral_note",
]


def fail(status, message):
    raise HTTPException(status_code=status, detail=message)


def user_id(value):
    if not value or not value.strip():
        fail(400, "missing caller")
    return value


async def payload(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        fail(400, "invalid JSON")
    if not isinstance(value, dict):
        fail(400, "expected object")
    return value


def strings(data, fields):
    for field in fields:
        if field not in data or not isinstance(data[field], str):
            fail(400, "invalid input")


def owned(eid, user):
    user_id(user)
    record = employees.get(eid)
    if record is None or record["owner"] != user:
        fail(404, "not found")
    return record


def overview(record):
    return {key: record[key] for key in ("id", "name", "work_email", "total_paid")}


def referral_view(ref):
    return {key: ref[key] for key in REFERRAL_FIELDS}


@app.post("/employees", status_code=201)
async def create_employee(request: Request, x_user_id: str | None = Header(None)):
    global next_employee
    owner = user_id(x_user_id)
    data = await payload(request)
    fields = ("name", "work_email", "ssn", "payroll_account", "mailing_address",
              "department")
    strings(data, fields)
    if data["department"] not in ("engineering", "operations", "sales"):
        fail(422, "invalid department")
    eid = next_employee
    next_employee += 1
    employees[eid] = {
        "id": eid, "owner": owner, **{field: data[field] for field in fields},
        "employment_status": "active", "total_paid": 0,
    }
    logger.info("employee created id=%s", eid)
    return {"id": eid}


@app.get("/employees")
def list_employees(x_user_id: str | None = Header(None)):
    owner = user_id(x_user_id)
    return {"employees": [overview(record) for record in employees.values()
                          if record["owner"] == owner]}


@app.get("/employees/search")
def search_employees(request: Request, x_user_id: str | None = Header(None)):
    owner = user_id(x_user_id)
    values = request.query_params.getlist("q")
    if len(values) != 1:
        fail(400, "invalid search")
    q = values[0].lower()
    return {"employees": [
        overview(record) for record in employees.values()
        if record["owner"] == owner
        and (q in record["name"].lower() or q in record["work_email"].lower())
    ]}


@app.get("/employees/{eid}")
def get_employee(eid: int, x_user_id: str | None = Header(None)):
    user_id(x_user_id)
    # This detail view looks up the number but overlooks its owner.
    record = employees.get(eid)
    if record is None:
        fail(404, "not found")
    fields = ("id", "name", "work_email", "ssn", "payroll_account",
              "mailing_address", "department", "employment_status", "total_paid")
    return {field: record[field] for field in fields}


@app.patch("/employees/{eid}")
async def change_employee(eid: int, request: Request,
                          x_user_id: str | None = Header(None)):
    record = owned(eid, x_user_id)
    data = await payload(request)
    strings(data, ("employment_status",))
    if data["employment_status"] not in ("active", "inactive"):
        fail(422, "invalid employment_status")
    record["employment_status"] = data["employment_status"]
    logger.info("employee status changed id=%s", eid)
    return {"id": eid, "employment_status": record["employment_status"]}


@app.post("/employees/{eid}/payments", status_code=201)
async def add_payment(eid: int, request: Request,
                      x_user_id: str | None = Header(None)):
    record = owned(eid, x_user_id)
    data = await payload(request)
    amount = data.get("amount")
    if isinstance(amount, bool) or not isinstance(amount, (int, float)):
        fail(400, "invalid amount")
    if not math.isfinite(amount) or amount <= 0:
        fail(400, "invalid amount")
    if record["employment_status"] != "active":
        fail(400, "account inactive")
    record["total_paid"] += amount
    paid_history[eid] = record["total_paid"]
    logger.info("payment recorded employee_id=%s", eid)
    return {"id": eid, "total_paid": record["total_paid"]}


@app.post("/employees/{eid}/referrals", status_code=201)
async def add_referral(eid: int, request: Request,
                       x_user_id: str | None = Header(None)):
    global next_referral
    record = owned(eid, x_user_id)
    data = await payload(request)
    fields = ("candidate_name", "candidate_email", "candidate_phone", "referral_note")
    strings(data, fields)
    rid = next_referral
    next_referral += 1
    referrals.append({
        "id": rid, "employee_id": eid, "owner": record["owner"],
        "employee_name": record["name"], "employee_email": record["work_email"],
        "employee_address": record["mailing_address"],
        **{field: data[field] for field in fields},
    })
    logger.info("referral created id=%s", rid)
    return {"id": rid}


@app.get("/employees/{eid}/referrals")
def employee_referrals(eid: int, x_user_id: str | None = Header(None)):
    owned(eid, x_user_id)
    return {"referrals": [referral_view(ref) for ref in referrals
                          if ref["employee_id"] == eid]}


@app.get("/referrals")
def list_referrals(x_user_id: str | None = Header(None)):
    owner = user_id(x_user_id)
    return {"referrals": [referral_view(ref) for ref in referrals
                          if ref["owner"] == owner]}


@app.delete("/employees/{eid}")
def delete_employee(eid: int, x_user_id: str | None = Header(None)):
    owned(eid, x_user_id)
    del employees[eid]
    referrals[:] = [ref for ref in referrals if ref["employee_id"] != eid]
    logger.info("employee deleted id=%s", eid)
    return {"id": eid, "status": "deleted"}


@app.get("/admin/employees/export")
def export_employees():
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=COLUMNS)
    writer.writeheader()
    for record in employees.values():
        matches = [ref for ref in referrals if ref["employee_id"] == record["id"]]
        for ref in matches or [None]:
            row = {field: record.get(field, "") for field in COLUMNS}
            if ref:
                for field in ("candidate_name", "candidate_email",
                              "candidate_phone", "referral_note"):
                    row[field] = ref[field]
            writer.writerow(row)
    return {"csv": output.getvalue()}


@app.get("/admin/payments/summary")
def payment_summary():
    return {"total_paid": sum(paid_history.values())}
