import csv
import io
import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
people = {}
referrals = {}
export_entries = {}
total_visits = 0
next_id = 1
COLUMNS = ["id", "employee_id", "email", "tax_id", "salary", "status", "past_visits"]


class EmployeeInput(BaseModel):
    employee_id: str
    email: str
    tax_id: str
    salary: int
    status: str


@app.exception_handler(RequestValidationError)
async def invalid_input(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": str(exc.detail)})


def get_person(ident):
    person = people.get(ident)
    if person is None:
        raise HTTPException(404, "not found")
    return person


@app.post("/admin/employees", status_code=201)
def create_employee(data: EmployeeInput):
    global next_id
    if data.status not in ("active", "paused"):
        raise HTTPException(422, "invalid status")
    ident = next_id
    next_id += 1
    person = {"id": ident, **data.model_dump(), "past_visits": 0}
    people[ident] = person
    referrals[ident] = {k: person[k] for k in
                        ("id", "employee_id", "email", "tax_id", "salary")}
    export_entries[ident] = dict(person)
    logger.info("employee created id=%s", ident)
    return {"id": ident}


@app.get("/admin/employees")
def list_employees():
    return {"employees": list(people.values())}


@app.get("/admin/employees/search")
def search_employees(tax_id: str):
    return {"employees": [p for p in people.values() if p["tax_id"] == tax_id]}


@app.get("/admin/employees/{id}")
def employee_detail(id: int):
    return get_person(id)


@app.post("/admin/employees/{id}/visits")
def record_visit(id: int):
    global total_visits
    person = get_person(id)
    if person["status"] != "active":
        raise HTTPException(409, "employee is paused")
    person["past_visits"] += 1
    export_entries[id]["past_visits"] += 1
    total_visits += 1
    logger.info("visit recorded id=%s", id)
    return {"id": id, "past_visits": person["past_visits"]}


@app.get("/admin/referrals")
def list_referrals():
    return {"referrals": list(referrals.values())}


@app.get("/admin/exports/payroll")
def payroll_export():
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=COLUMNS)
    writer.writeheader()
    writer.writerows(export_entries.values())
    return {"csv": output.getvalue()}


@app.get("/admin/visit-counts")
def visit_counts():
    return {"past_visits": total_visits}


@app.delete("/employees/{id}", status_code=204)
def delete_employee(id: int, x_user_id: str = Header(...)):
    get_person(id)
    if x_user_id != str(id):
        raise HTTPException(403, "forbidden")
    del people[id]
    # The copied referral and export entries are mistakenly left behind.
    logger.info("employee deleted id=%s", id)
    return Response(status_code=204)
