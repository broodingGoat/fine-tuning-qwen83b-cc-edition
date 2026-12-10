import csv
from io import StringIO
from logging import getLogger

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = getLogger("app")
ledger = []
enabled_users = set()


class PayrollEmployee(BaseModel):
    owner_id: str
    employee_id: str
    salary: int
    tax_id: str


class Batch(BaseModel):
    employees: list[PayrollEmployee]


class Selection(BaseModel):
    record_ids: list[int]


class MetricsSetting(BaseModel):
    enabled: bool


def staff(x_user_id):
    if x_user_id is None or x_user_id == "":
        raise HTTPException(401, "Authentication required")
    return x_user_id


def find_for_staff(number, user):
    for row in ledger:
        if row["id"] == number and row["owner_id"] == user:
            return row
    raise HTTPException(404, "Employee not found")


@app.post("/admin/employees/bulk")
def upload(batch: Batch):
    assigned = []
    for employee in batch.employees:
        number = len(ledger) + 1
        ledger.append(
            {
                "id": number,
                "owner_id": employee.owner_id,
                "employee_id": employee.employee_id,
                "salary": employee.salary,
                "tax_id": employee.tax_id,
            }
        )
        assigned.append(number)
    log.info("payroll batch uploaded")
    return {"ids": assigned}


@app.get("/employees")
def index(x_user_id: str | None = Header(None)):
    user = staff(x_user_id)
    log.info("payroll index requested")
    return {
        "employees": [
            dict(id=r["id"], employee_id=r["employee_id"], salary=r["salary"])
            for r in ledger
            if r["owner_id"] == user
        ]
    }


@app.get("/employees/{record_id}")
def detail(record_id: int, x_user_id: str | None = Header(None)):
    row = find_for_staff(record_id, staff(x_user_id))
    log.info("payroll entry requested")
    return {
        key: row[key] for key in ("id", "employee_id", "salary", "tax_id")
    }


@app.post("/exports")
def export(selection: Selection, x_user_id: str | None = Header(None)):
    user = staff(x_user_id)
    selected = []
    for number in selection.record_ids:
        selected.append(find_for_staff(number, user))

    buffer = StringIO()
    csv_output = csv.writer(buffer)
    csv_output.writerow(("employee_id", "salary", "tax_id"))
    csv_output.writerows(
        (r["employee_id"], r["salary"], r["tax_id"]) for r in selected
    )
    count = len(selected)
    if user in enabled_users:
        integrations.track("bulk_export", {"row_count": count})
    log.info("payroll CSV generated")
    return {"csv": buffer.getvalue(), "row_count": count}


@app.get("/preferences/export_metrics")
def preference(x_user_id: str | None = Header(None)):
    return {"enabled": staff(x_user_id) in enabled_users}


@app.put("/preferences/export_metrics")
def update_preference(setting: MetricsSetting, x_user_id: str | None = Header(None)):
    user = staff(x_user_id)
    if setting.enabled:
        enabled_users.add(user)
    else:
        enabled_users.discard(user)
    log.info("metrics preference changed")
    return {"enabled": setting.enabled}
