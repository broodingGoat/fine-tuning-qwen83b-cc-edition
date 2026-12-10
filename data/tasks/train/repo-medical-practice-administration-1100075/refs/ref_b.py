import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
employees: dict[str, dict] = {}
charts: dict[str, dict] = {}
history: dict[str, list[dict]] = {}
numbers = count(1)


class Employee(BaseModel):
    staff_id: str
    display_name: str
    work_email: str
    mobile_phone: str
    role: str


class Chart(BaseModel):
    record_id: str
    preferred_name: str
    city: str
    birth_date: str
    emergency_contact_phone: str
    chart_number: str
    visit_notes: str


class Revision(BaseModel):
    preferred_name: str | None = None
    city: str | None = None
    birth_date: str | None = None
    emergency_contact_phone: str | None = None
    chart_number: str | None = None
    visit_notes: str | None = None


def require_employee(identity):
    employee = employees.get(identity)
    if employee is None:
        raise HTTPException(404, "Not found")
    return employee


def require_chart(key):
    chart = charts.get(key)
    if chart is None:
        raise HTTPException(404, "Not found")
    return chart


def employee_summary(employee):
    return {
        "staff_id": employee["staff_id"],
        "display_name": employee["display_name"],
        "role": employee["role"],
    }


def chart_summary(chart):
    return {
        "record_id": chart["record_id"],
        "preferred_name": chart["preferred_name"],
        "city": chart["city"],
    }


def record_activity(key, identity, action):
    history[key].append(
        {"staff_id": identity, "action": action, "sequence": next(numbers)}
    )


@app.post("/admin/staff")
def add_employee(body: Employee):
    employee = body.dict()
    employees[employee["staff_id"]] = employee
    logger.debug("staff setup completed")
    return employee_summary(employee)


@app.post("/admin/patients")
def add_chart(body: Chart):
    chart = body.dict()
    charts[chart["record_id"]] = chart
    history[chart["record_id"]] = []
    logger.info("chart setup completed")
    return chart_summary(chart)


@app.get("/staff/me")
def my_identity(x_user_id: str | None = Header(default=None)):
    employee = require_employee(x_user_id)
    logger.debug("staff identity opened")
    return employee_summary(employee)


@app.get("/patients/{record_id}")
def open_chart(record_id: str, x_user_id: str | None = Header(default=None)):
    require_employee(x_user_id)
    chart = require_chart(record_id)
    record_activity(record_id, x_user_id, "view")
    logger.info("chart view completed")
    return chart_summary(chart)


@app.patch("/patients/{record_id}")
def revise_chart(record_id: str, body: Revision, x_user_id: str | None = Header(default=None)):
    require_employee(x_user_id)
    chart = require_chart(record_id)
    for field, value in body.dict(exclude_unset=True).items():
        chart[field] = value
    record_activity(record_id, x_user_id, "edit")
    logger.info("chart edit completed")
    return chart_summary(chart)


@app.get("/patients/{record_id}/access-history")
def activity(record_id: str, x_user_id: str | None = Header(default=None)):
    require_employee(x_user_id)
    require_chart(record_id)
    result = []
    for entry in history[record_id]:
        result.append(
            {
                "staff_id": entry["staff_id"],
                "display_name": employees[entry["staff_id"]]["display_name"],
                "action": entry["action"],
                "sequence": entry["sequence"],
            }
        )
    logger.info("chart history opened")
    return {"record_id": record_id, "events": result}
