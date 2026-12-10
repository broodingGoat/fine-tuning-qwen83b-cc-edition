import csv
import io
import itertools
import logging
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from fastapi import FastAPI, Header, HTTPException

import integrations


app = FastAPI()
log = logging.getLogger("app")


class ExportStore:
    def __init__(self):
        self.ids = itertools.count(1)
        self.rows = {}

    def insert(self, owner, fields):
        number = next(self.ids)
        self.rows[number] = (owner, fields)
        return number

    def for_user(self, owner):
        return [
            (number, fields)
            for number, (record_owner, fields) in self.rows.items()
            if record_owner == owner
        ]

    def find(self, number, owner):
        row = self.rows.get(number)
        if row is None or row[0] != owner:
            raise HTTPException(404, "Export not found")
        return row[1]

    def prune(self, cutoff):
        expired = [
            number for number, (_, fields) in self.rows.items()
            if fields["created_on"] < cutoff
        ]
        for number in expired:
            self.rows.pop(number)
        return len(expired), len(self.rows)


store = ExportStore()


def invalid():
    raise HTTPException(400, "Invalid request")


def iso_day(value):
    if not isinstance(value, str):
        invalid()
    try:
        return date.fromisoformat(value)
    except ValueError:
        invalid()


def identity(header):
    if header is None or not header.strip():
        invalid()
    return header


def accepted_fields(payload):
    employee = payload.get("employee_id")
    salary = payload.get("salary")
    tax = payload.get("tax_id")
    if any(not isinstance(v, str) or not v for v in (employee, salary, tax)):
        invalid()
    try:
        numeric_salary = Decimal(salary)
    except InvalidOperation:
        invalid()
    if not numeric_salary.is_finite() or numeric_salary < 0:
        invalid()
    return {
        "employee_id": employee,
        "salary": salary,
        "tax_id": tax,
        "created_on": iso_day(payload.get("created_on")),
    }


def dashboard(number, fields):
    return {
        "export_id": number,
        "employee_id": fields["employee_id"],
        "created_on": fields["created_on"].isoformat(),
    }


@app.post("/exports")
def create(payload: dict, x_user_id: str | None = Header(None)):
    fields = accepted_fields(payload)
    number = store.insert(identity(x_user_id), fields)
    log.info("created export id=%d", number)
    return {"export_id": number, "created_on": fields["created_on"].isoformat()}


@app.get("/exports")
def index(x_user_id: str | None = Header(None)):
    return {
        "exports": [
            dashboard(number, fields)
            for number, fields in store.for_user(identity(x_user_id))
        ]
    }


@app.get("/exports/{export_id}")
def show(export_id: int, x_user_id: str | None = Header(None)):
    return dashboard(export_id, store.find(export_id, identity(x_user_id)))


@app.get("/exports/{export_id}/csv")
def download(export_id: int, x_user_id: str | None = Header(None)):
    fields = store.find(export_id, identity(x_user_id))
    buffer = io.StringIO(newline="")
    rows = csv.writer(buffer)
    rows.writerow(("employee_id", "salary", "tax_id"))
    rows.writerow(tuple(fields[name] for name in ("employee_id", "salary", "tax_id")))
    return {"export_id": export_id, "csv": buffer.getvalue()}


@app.post("/admin/retention/run")
def retention(payload: dict):
    today = iso_day(payload.get("today"))
    removed, remaining = store.prune(today - timedelta(days=30))
    result = {"removed_count": removed, "remaining_count": remaining}
    integrations.track("payroll_retention_run", properties=result.copy())
    log.info("retention completed; removed=%d", removed)
    return result
