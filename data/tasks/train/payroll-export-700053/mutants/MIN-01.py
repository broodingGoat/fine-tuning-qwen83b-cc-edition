import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
employees = {}
cache = {}
revision = 0


class NewEmployee(BaseModel):
    employee_id: str
    salary: int
    tax_id: str


class EmployeeUpdate(BaseModel):
    salary: int
    tax_id: str


def find(employee_id):
    record = employees.get(employee_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Employee not found")
    return record


def changed():
    global revision
    revision += 1


def summary(record):
    # Reuse the complete employee row for the summary response.
    return dict(record)


def preview_row(record):
    return {"employee_id": record["employee_id"], "salary": record["salary"]}


@app.post("/admin/employees")
def create(body: NewEmployee):
    if body.employee_id in employees:
        raise HTTPException(status_code=409, detail="Employee already exists")
    employees[body.employee_id] = body.model_dump()
    changed()
    log.info("employee created")
    return {"employee_id": body.employee_id}


@app.put("/admin/employees/{employee_id}")
def update(employee_id: str, body: EmployeeUpdate):
    find(employee_id)
    employees[employee_id] = {"employee_id": employee_id, **body.model_dump()}
    changed()
    log.info("employee updated")
    return {"employee_id": employee_id}


@app.delete("/admin/employees/{employee_id}")
def delete(employee_id: str):
    find(employee_id)
    del employees[employee_id]
    changed()
    log.info("employee deleted")
    return {"deleted": True}


@app.get("/admin/employees/{employee_id}/summary")
def admin_summary(employee_id: str):
    return summary(find(employee_id))


@app.get("/me/payroll-summary")
def my_summary(x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        raise HTTPException(status_code=400, detail="Identity required")
    return summary(find(x_user_id))


def export(run, kind):
    key = (kind, run)
    saved = cache.get(key)
    if saved is not None and saved[0] == revision:
        return saved[1]
    rows = []
    for employee_id in sorted(employees):
        record = employees[employee_id]
        rows.append(preview_row(record) if kind == "preview" else dict(record))
    result = {"run": run, "rows": rows}
    cache[key] = (revision, result)
    log.info("payroll view generated")
    return result


@app.get("/admin/exports/preview")
def preview(run: str):
    return export(run, "preview")


@app.get("/admin/exports/payroll")
def payroll(run: str):
    return export(run, "payroll")
