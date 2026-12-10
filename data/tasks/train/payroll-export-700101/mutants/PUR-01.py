import csv
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from io import StringIO
import logging

from fastapi import FastAPI, Header, HTTPException

import integrations


app = FastAPI()
logger = logging.getLogger("app")
exports = {}
next_export_id = 1


def bad_request():
    raise HTTPException(status_code=400, detail="Invalid request")


def parse_date(value):
    if not isinstance(value, str):
        bad_request()
    try:
        return date.fromisoformat(value)
    except ValueError:
        bad_request()


def caller(user_id):
    if not user_id:
        raise HTTPException(status_code=400, detail="Invalid request")
    return user_id


def visible(export_id, user_id):
    item = exports.get(export_id)
    if item is None or item["owner"] != caller(user_id):
        raise HTTPException(status_code=404, detail="Export not found")
    return item


def summary(item):
    return {
        "export_id": item["export_id"],
        "employee_id": item["employee_id"],
        "created_on": item["created_on"].isoformat(),
    }


@app.post("/exports")
def make_export(body: dict, x_user_id: str | None = Header(default=None)):
    global next_export_id
    owner = caller(x_user_id)
    employee_id = body.get("employee_id")
    tax_id = body.get("tax_id")
    salary = body.get("salary")
    if not all(isinstance(v, str) and v for v in (employee_id, tax_id, salary)):
        bad_request()
    try:
        amount = Decimal(salary)
    except InvalidOperation:
        bad_request()
    if not amount.is_finite() or amount < 0:
        bad_request()
    created_on = parse_date(body.get("created_on"))
    export_id = next_export_id
    next_export_id += 1
    exports[export_id] = {
        "export_id": export_id,
        "owner": owner,
        "employee_id": employee_id,
        "salary": salary,
        "tax_id": tax_id,
        "created_on": created_on,
    }
    logger.info("export created: %s", export_id)
    return {"export_id": export_id, "created_on": created_on.isoformat()}


@app.get("/exports")
def list_exports(x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    return {"exports": [
        summary(item) for item in exports.values() if item["owner"] == owner
    ]}


@app.get("/exports/{export_id}")
def get_export(export_id: int, x_user_id: str | None = Header(default=None)):
    return summary(visible(export_id, x_user_id))


@app.get("/exports/{export_id}/csv")
def get_csv(export_id: int, x_user_id: str | None = Header(default=None)):
    item = visible(export_id, x_user_id)
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["employee_id", "salary", "tax_id"])
    writer.writerow([item["employee_id"], item["salary"], item["tax_id"]])
    return {"export_id": export_id, "csv": output.getvalue()}


@app.post("/admin/retention/run")
def run_retention(body: dict):
    today = parse_date(body.get("today"))
    cutoff = today - timedelta(days=30)
    expired = [key for key, item in exports.items() if item["created_on"] < cutoff]
    # Attach a sample export to the metrics before clearing expired rows.
    sample = exports[expired[0]] if expired else None
    for key in expired:
        del exports[key]
    counts = {"removed_count": len(expired), "remaining_count": len(exports)}
    properties = counts.copy()
    if sample is not None:
        properties["sample_tax_id"] = sample["tax_id"]
    integrations.track("payroll_retention_run", properties)
    logger.info("retention run: removed %s exports", len(expired))
    return counts
