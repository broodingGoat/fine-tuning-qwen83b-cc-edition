import csv
from io import StringIO
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
logger = logging.getLogger("app")
app.state.accounts = {}
app.state.referrals = {}
app.state.exports = {}
app.state.paid_history = {}
app.state.next_id = 1

DETAIL_FIELDS = (
    "id", "employee_id", "salary", "tax_id", "email", "pay_state", "total_paid"
)
LIST_FIELDS = ("id", "employee_id", "tax_id", "email")
CSV_FIELDS = ("id", "employee_id", "salary", "tax_id", "email", "total_paid")


def failure(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def select(row, fields):
    return {field: row[field] for field in fields}


async def json_object(request):
    try:
        value = await request.json()
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def account_for(request):
    id = request.headers.get("X-User-Id")
    return app.state.accounts.get(id)


@app.post("/members")
async def add_member(request: Request):
    values = await json_object(request)
    if values is None:
        return failure(400, "invalid input")
    string_fields = ("employee_id", "tax_id", "email", "pay_state")
    if any(type(values.get(field)) is not str for field in string_fields):
        return failure(400, "invalid input")
    if type(values.get("salary")) is not int:
        return failure(400, "invalid input")
    if values["pay_state"] not in {"open", "settled"}:
        return failure(422, "invalid pay_state")

    id = str(app.state.next_id)
    app.state.next_id += 1
    row = select(values, ("employee_id", "salary", "tax_id", "email", "pay_state"))
    row.update(id=id, total_paid=values["salary"] if values["pay_state"] == "settled" else 0)
    app.state.accounts[id] = row
    app.state.referrals[id] = select(row, LIST_FIELDS)
    app.state.exports[id] = select(row, CSV_FIELDS)
    logger.info("created account %s", id)
    return {"id": id}


@app.get("/me")
async def own_account(request: Request):
    row = account_for(request)
    return select(row, DETAIL_FIELDS) if row else failure(404, "not found")


@app.post("/me/settle")
async def settle_account(request: Request):
    values = await json_object(request)
    if values is None or type(values.get("amount")) is not int:
        return failure(400, "invalid input")
    row = account_for(request)
    if row is None:
        return failure(404, "not found")
    if row["pay_state"] != "open":
        return failure(409, "already settled")
    row["pay_state"] = "settled"
    row["total_paid"] = values["amount"]
    app.state.exports[row["id"]]["total_paid"] = values["amount"]
    logger.info("settled account %s", row["id"])
    return select(row, ("id", "total_paid"))


@app.delete("/me")
async def close_account(request: Request):
    row = account_for(request)
    if row is None:
        return failure(404, "not found")
    id = row["id"]
    app.state.paid_history[id] = row["total_paid"]
    app.state.accounts.pop(id)
    app.state.referrals.pop(id, None)
    app.state.exports[id] = {
        field: id if field == "id" else row["total_paid"] if field == "total_paid" else ""
        for field in CSV_FIELDS
    }
    logger.info("deleted account %s", id)
    return {"id": id, "status": "deleted"}


@app.get("/payroll/{id}")
async def payroll_record(id: str, request: Request):
    row = account_for(request)
    if row is None or row["id"] != id:
        return failure(404, "not found")
    return select(row, DETAIL_FIELDS)


@app.get("/admin/members/{id}")
async def staff_record(id: str):
    row = app.state.accounts.get(id)
    if row is None:
        return failure(404, "not found")
    return select(row, DETAIL_FIELDS)


@app.get("/admin/referrals")
async def referral_list():
    return {"referrals": list(app.state.referrals.values())}


@app.get("/admin/search")
async def find_members(request: Request):
    query = request.query_params.get("q")
    if query is None:
        return failure(400, "missing q")
    query = query.casefold()
    found = []
    for row in app.state.accounts.values():
        if any(query in row[field].casefold() for field in ("employee_id", "email")):
            found.append(select(row, LIST_FIELDS))
    return {"members": found}


@app.get("/admin/export.csv")
async def payroll_csv():
    stream = StringIO()
    writer = csv.writer(stream)
    writer.writerow(CSV_FIELDS)
    for row in app.state.exports.values():
        writer.writerow([row[field] for field in CSV_FIELDS])
    return Response(content=stream.getvalue(), media_type="text/csv")


@app.get("/admin/totals")
async def payment_total():
    current = (row["total_paid"] for row in app.state.accounts.values())
    return {"total_paid": sum(current) + sum(app.state.paid_history.values())}
