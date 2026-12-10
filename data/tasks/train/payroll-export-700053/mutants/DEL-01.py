import logging
from copy import deepcopy

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
store = {}
views = {}


class Employee(BaseModel):
    employee_id: str
    salary: int
    tax_id: str


class PayDetails(BaseModel):
    salary: int
    tax_id: str


def get_employee(key):
    try:
        return store[key]
    except KeyError:
        raise HTTPException(404, "Employee not found")


def reset_views():
    views.clear()


def display(row):
    return {"employee_id": row.employee_id, "salary": row.salary}


@app.post("/admin/employees")
def add_employee(data: Employee):
    if data.employee_id in store:
        raise HTTPException(409, "Employee already exists")
    store[data.employee_id] = data
    reset_views()
    logger.info("employee created")
    return {"employee_id": data.employee_id}


@app.put("/admin/employees/{employee_id}")
def change_employee(employee_id: str, data: PayDetails):
    get_employee(employee_id)
    store[employee_id] = Employee(employee_id=employee_id, **data.model_dump())
    reset_views()
    logger.info("employee updated")
    return {"employee_id": employee_id}


@app.delete("/admin/employees/{employee_id}")
def remove_employee(employee_id: str):
    get_employee(employee_id)
    store.pop(employee_id)
    # Existing run views remain in the cache after this removal.
    logger.info("employee deleted")
    return {"deleted": True}


@app.get("/admin/employees/{employee_id}/summary")
def employee_summary(employee_id: str):
    return display(get_employee(employee_id))


@app.get("/me/payroll-summary")
def own_summary(x_user_id: str | None = Header(default=None)):
    if x_user_id is None or x_user_id == "":
        raise HTTPException(400, "Identity required")
    return display(get_employee(x_user_id))


def make_view(run, columns):
    key = (run, columns)
    if key not in views:
        rows = []
        for employee_id in sorted(store):
            employee = store[employee_id]
            rows.append(
                display(employee)
                if columns == "preview"
                else employee.model_dump()
            )
        views[key] = {"run": run, "rows": rows}
        logger.info("payroll view generated")
    return deepcopy(views[key])


@app.get("/admin/exports/preview")
def export_preview(run: str):
    return make_view(run, "preview")


@app.get("/admin/exports/payroll")
def export_payroll(run: str):
    return make_view(run, "payroll")
