import csv
from io import StringIO
import logging
from math import isfinite

from fastapi import FastAPI, Header, HTTPException, Request

app = FastAPI()
log = logging.getLogger("app")

state = {
    "accounts": {}, "recommendations": {}, "ledger": {},
    "employee_seq": 0, "referral_seq": 0,
}
ACCOUNT_FIELDS = (
    "name", "work_email", "ssn", "payroll_account", "mailing_address", "department",
)
CANDIDATE_FIELDS = (
    "candidate_name", "candidate_email", "candidate_phone", "referral_note",
)
REF_FIELDS = (
    "id", "employee_name", "employee_email", "employee_address", *CANDIDATE_FIELDS,
)
EXPORT_FIELDS = ("id", *ACCOUNT_FIELDS, "total_paid", *CANDIDATE_FIELDS)


def error(code, text):
    raise HTTPException(status_code=code, detail=text)


def caller(header):
    if not isinstance(header, str) or not header.strip():
        error(400, "missing caller")
    return header


async def body(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeError):
        error(400, "invalid JSON")
    if type(data) is not dict:
        error(400, "invalid input")
    return data


def required_strings(data, names):
    if any(type(data.get(name)) is not str for name in names):
        error(400, "invalid input")


def account_for(account_id, header):
    owner = caller(header)
    account = state["accounts"].get(account_id)
    if account is None or account["owner"] != owner:
        error(404, "not found")
    return account


def account_preview(account):
    return {key: account[key] for key in ("id", "name", "work_email", "total_paid")}


def recommendation_preview(entry):
    return {key: entry[key] for key in REF_FIELDS}


@app.post("/employees", status_code=201)
async def register(request: Request, x_user_id: str | None = Header(None)):
    owner = caller(x_user_id)
    values = await body(request)
    required_strings(values, ACCOUNT_FIELDS)
    if values["department"] not in {"engineering", "operations", "sales"}:
        error(422, "invalid department")
    state["employee_seq"] += 1
    account_id = state["employee_seq"]
    state["accounts"][account_id] = dict(
        id=account_id, owner=owner, employment_status="active", total_paid=0,
        **{field: values[field] for field in ACCOUNT_FIELDS},
    )
    log.info("registered account %d", account_id)
    return {"id": account_id}


@app.get("/employees")
def accounts(x_user_id: str | None = Header(None)):
    owner = caller(x_user_id)
    return {
        "employees": [
            account_preview(row) for row in state["accounts"].values()
            if row["owner"] == owner
        ]
    }


@app.get("/employees/search")
def find_accounts(request: Request, x_user_id: str | None = Header(None)):
    owner = caller(x_user_id)
    terms = request.query_params.getlist("q")
    if len(terms) != 1:
        error(400, "invalid search")
    term = terms[0].casefold()
    results = []
    for row in state["accounts"].values():
        if row["owner"] == owner and any(
            term in row[field].casefold() for field in ("name", "work_email")
        ):
            results.append(account_preview(row))
    return {"employees": results}


@app.get("/employees/{id}")
def account_detail(id: int, x_user_id: str | None = Header(None)):
    row = account_for(id, x_user_id)
    fields = (*ACCOUNT_FIELDS, "id", "employment_status", "total_paid")
    return {field: row[field] for field in fields}


@app.patch("/employees/{id}")
async def set_employment_status(id: int, request: Request,
                                x_user_id: str | None = Header(None)):
    row = account_for(id, x_user_id)
    values = await body(request)
    required_strings(values, ("employment_status",))
    status = values["employment_status"]
    if status not in {"active", "inactive"}:
        error(422, "invalid employment_status")
    row["employment_status"] = status
    log.info("employment status updated account %d", id)
    return {"id": id, "employment_status": status}


@app.post("/employees/{id}/payments", status_code=201)
async def record_pay(id: int, request: Request,
                     x_user_id: str | None = Header(None)):
    row = account_for(id, x_user_id)
    values = await body(request)
    amount = values.get("amount")
    if type(amount) not in (int, float):
        error(400, "invalid amount")
    if not isfinite(amount) or amount <= 0:
        error(400, "invalid amount")
    if row["employment_status"] != "active":
        error(400, "account inactive")
    row["total_paid"] += amount
    state["ledger"][id] = row["total_paid"]
    log.info("pay recorded account %d", id)
    return {"id": id, "total_paid": row["total_paid"]}


@app.post("/employees/{id}/referrals", status_code=201)
async def recommend(id: int, request: Request,
                    x_user_id: str | None = Header(None)):
    row = account_for(id, x_user_id)
    values = await body(request)
    required_strings(values, CANDIDATE_FIELDS)
    state["referral_seq"] += 1
    rid = state["referral_seq"]
    state["recommendations"][rid] = {
        "id": rid, "source_id": id, "owner": row["owner"],
        "employee_name": row["name"], "employee_email": row["work_email"],
        "employee_address": row["mailing_address"],
        **{field: values[field] for field in CANDIDATE_FIELDS},
    }
    log.info("recommendation created %d", rid)
    return {"id": rid}


@app.get("/employees/{id}/referrals")
def recommendations_for_account(id: int, x_user_id: str | None = Header(None)):
    account_for(id, x_user_id)
    return {
        "referrals": [
            recommendation_preview(entry)
            for entry in state["recommendations"].values()
            if entry["source_id"] == id
        ]
    }


@app.get("/referrals")
def recommendations(x_user_id: str | None = Header(None)):
    owner = caller(x_user_id)
    return {
        "referrals": [
            recommendation_preview(entry)
            for entry in state["recommendations"].values()
            if entry["owner"] == owner
        ]
    }


@app.delete("/employees/{id}")
def unregister(id: int, x_user_id: str | None = Header(None)):
    account_for(id, x_user_id)
    state["accounts"].pop(id)
    stale = [
        rid for rid, entry in state["recommendations"].items()
        if entry["source_id"] == id
    ]
    for rid in stale:
        del state["recommendations"][rid]
    log.info("account deleted %d", id)
    return {"id": id, "status": "deleted"}


@app.get("/admin/employees/export")
def payroll_export():
    stream = StringIO()
    writer = csv.DictWriter(stream, fieldnames=EXPORT_FIELDS)
    writer.writeheader()
    for row in state["accounts"].values():
        related = [
            entry for entry in state["recommendations"].values()
            if entry["source_id"] == row["id"]
        ]
        for entry in related or [None]:
            export_row = {field: row.get(field, "") for field in EXPORT_FIELDS}
            if entry is not None:
                export_row.update({field: entry[field] for field in CANDIDATE_FIELDS})
            writer.writerow(export_row)
    return {"csv": stream.getvalue()}


@app.get("/admin/payments/summary")
def total_pay():
    return {"total_paid": sum(state["ledger"].values())}
