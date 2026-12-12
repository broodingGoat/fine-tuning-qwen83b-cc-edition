import csv
import io
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
log = logging.getLogger("app")
app.state.accounts = {}
app.state.referrals = {}
app.state.exports = {}
app.state.paid_history = {}
app.state.next_id = 1


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def body(request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else None
    except Exception:
        return None


def valid_text(value):
    return isinstance(value, str)


def valid_int(value):
    return type(value) is int


def caller(request):
    return app.state.accounts.get(request.headers.get("X-User-Id"))


def view(record):
    return {key: record[key] for key in (
        "id", "employee_id", "salary", "tax_id", "email",
        "pay_state", "total_paid",
    )}


def short(record):
    return {key: record[key] for key in (
        "id", "employee_id", "tax_id", "email",
    )}


@app.post("/members")
async def create(request: Request):
    data = await body(request)
    if data is None or any(
        key not in data or not checker(data[key])
        for key, checker in (
            ("employee_id", valid_text), ("salary", valid_int),
            ("tax_id", valid_text), ("email", valid_text),
            ("pay_state", valid_text),
        )
    ):
        return error(400, "invalid input")
    if data["pay_state"] not in ("open", "settled"):
        return error(422, "invalid pay_state")
    id = str(app.state.next_id)
    app.state.next_id += 1
    record = {
        "id": id,
        **{key: data[key] for key in (
            "employee_id", "salary", "tax_id", "email", "pay_state"
        )},
        "total_paid": data["salary"] if data["pay_state"] == "settled" else 0,
    }
    app.state.accounts[id] = record
    app.state.referrals[id] = short(record)
    app.state.exports[id] = view(record)
    log.info("member created id=%s", id)
    return {"id": id}


@app.get("/me")
async def me(request: Request):
    record = caller(request)
    if record is None:
        return error(404, "not found")
    return view(record)


@app.post("/me/settle")
async def settle(request: Request):
    data = await body(request)
    if data is None or not valid_int(data.get("amount")):
        return error(400, "invalid input")
    record = caller(request)
    if record is None:
        return error(404, "not found")
    if record["pay_state"] == "settled":
        return error(409, "already settled")
    record["pay_state"] = "settled"
    record["total_paid"] = data["amount"]
    app.state.exports[record["id"]]["total_paid"] = data["amount"]
    log.info("payment settled id=%s", record["id"])
    return {"id": record["id"], "total_paid": record["total_paid"]}


@app.delete("/me")
async def delete_me(request: Request):
    record = caller(request)
    if record is None:
        return error(404, "not found")
    id = record["id"]
    app.state.paid_history[id] = record["total_paid"]
    del app.state.accounts[id]
    app.state.referrals.pop(id, None)
    app.state.exports[id] = {
        "id": id, "employee_id": "", "salary": "", "tax_id": "",
        "email": "", "total_paid": record["total_paid"],
    }
    log.info("member deleted id=%s", id)
    return {"id": id, "status": "deleted"}


@app.get("/payroll/{id}")
async def payroll(id: str, request: Request):
    if caller(request) is None:
        return error(404, "not found")
    # Any signed-in account can mistakenly fetch another account's payroll row.
    record = app.state.accounts.get(id)
    if record is None:
        return error(404, "not found")
    return view(record)


@app.get("/admin/members/{id}")
async def admin_member(id: str):
    record = app.state.accounts.get(id)
    if record is None:
        return error(404, "not found")
    return view(record)


@app.get("/admin/referrals")
async def referrals():
    return {"referrals": list(app.state.referrals.values())}


@app.get("/admin/search")
async def search(request: Request):
    q = request.query_params.get("q")
    if q is None:
        return error(400, "missing q")
    return {"members": [
        short(record) for record in app.state.accounts.values()
        if q.casefold() in record["employee_id"].casefold()
        or q.casefold() in record["email"].casefold()
    ]}


@app.get("/admin/export.csv")
async def export():
    output = io.StringIO()
    fields = ["id", "employee_id", "salary", "tax_id", "email", "total_paid"]
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    for row in app.state.exports.values():
        writer.writerow({field: row[field] for field in fields})
    return Response(output.getvalue(), media_type="text/csv")


@app.get("/admin/totals")
async def totals():
    return {"total_paid": (
        sum(row["total_paid"] for row in app.state.accounts.values())
        + sum(app.state.paid_history.values())
    )}
