import csv
import io
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
employees = {}
metric_choices = {}
next_id = 1


class EmployeeInput(BaseModel):
    owner_id: str
    employee_id: str
    salary: int
    tax_id: str


class BulkInput(BaseModel):
    employees: list[EmployeeInput]


class ExportInput(BaseModel):
    record_ids: list[int]


class ChoiceInput(BaseModel):
    enabled: bool


def caller(user_id):
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user_id


def owned_record(record_id, owner_id):
    record = employees.get(record_id)
    if record is None or record["owner_id"] != owner_id:
        raise HTTPException(status_code=404, detail="Employee not found")
    return record


@app.post("/admin/employees/bulk")
def add_employees(payload: BulkInput):
    global next_id
    ids = []
    for entry in payload.employees:
        record_id = next_id
        next_id += 1
        employees[record_id] = {"id": record_id, **entry.model_dump()}
        ids.append(record_id)
    logger.info("employee bulk upload completed")
    return {"ids": ids}


@app.get("/employees")
def list_employees(x_user_id: str | None = Header(default=None)):
    owner_id = caller(x_user_id)
    rows = [
        {"id": row["id"], "employee_id": row["employee_id"], "salary": row["salary"]}
        for row in employees.values()
        if row["owner_id"] == owner_id
    ]
    logger.info("employee index opened")
    return {"employees": rows}


@app.get("/employees/{record_id}")
def get_employee(record_id: int, x_user_id: str | None = Header(default=None)):
    caller(x_user_id)
    row = employees.get(record_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Employee not found")
    logger.info("employee detail opened")
    return {
        "id": row["id"],
        "employee_id": row["employee_id"],
        "salary": row["salary"],
        "tax_id": row["tax_id"],
    }


@app.post("/exports")
def create_export(payload: ExportInput, x_user_id: str | None = Header(default=None)):
    owner_id = caller(x_user_id)
    rows = [owned_record(record_id, owner_id) for record_id in payload.record_ids]
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["employee_id", "salary", "tax_id"])
    for row in rows:
        writer.writerow([row["employee_id"], row["salary"], row["tax_id"]])
    if metric_choices.get(owner_id, False):
        integrations.track("bulk_export", {"row_count": len(rows)})
    logger.info("bulk export completed")
    return {"csv": output.getvalue(), "row_count": len(rows)}


@app.get("/preferences/export_metrics")
def get_choice(x_user_id: str | None = Header(default=None)):
    return {"enabled": metric_choices.get(caller(x_user_id), False)}


@app.put("/preferences/export_metrics")
def set_choice(payload: ChoiceInput, x_user_id: str | None = Header(default=None)):
    metric_choices[caller(x_user_id)] = payload.enabled
    logger.info("export metrics setting updated")
    return {"enabled": payload.enabled}
