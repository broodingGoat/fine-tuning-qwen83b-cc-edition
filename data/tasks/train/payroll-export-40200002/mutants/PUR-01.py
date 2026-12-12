import csv
import io
import logging
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import integrations

app = FastAPI()
log = logging.getLogger("app")
employees = {}
exports = {}
next_employee_id = 1
next_export_id = 1


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid request"})


class EmployeeInput(BaseModel):
    employee_id: str = Field(strict=True)
    salary: int = Field(strict=True)
    tax_id: str = Field(strict=True)
    receipt_email: str = Field(strict=True)
    survey_phone: str = Field(strict=True)
    research_surveys: Optional[str] = Field(default=None, strict=True)


class ExportInput(BaseModel):
    period: str = Field(strict=True)


class CampaignInput(BaseModel):
    message: str = Field(strict=True)


def own_employee(user_id):
    record = employees.get(user_id)
    if record is None:
        raise HTTPException(status_code=404, detail="not found")
    return record


@app.post("/employees", status_code=201)
def create_employee(body: EmployeeInput, x_user_id: str = Header(...)):
    global next_employee_id
    if body.research_surveys not in (None, "yes", "no"):
        return JSONResponse(
            status_code=400,
            content={"error": "research_surveys must be one of: yes, no"},
        )
    if x_user_id in employees:
        return JSONResponse(status_code=409, content={"error": "profile exists"})
    record_id = next_employee_id
    next_employee_id += 1
    employees[x_user_id] = {"id": record_id, **body.model_dump()}
    log.info("employee created id=%s", record_id)
    return {"id": record_id}


@app.post("/me/exports", status_code=201)
def create_export(body: ExportInput, x_user_id: str = Header(...)):
    global next_export_id
    employee = own_employee(x_user_id)
    if any(
        item["owner"] == x_user_id and item["period"] == body.period
        for item in exports.values()
    ):
        return JSONResponse(status_code=409, content={"error": "export exists"})
    export_id = next_export_id
    next_export_id += 1
    exports[export_id] = {"owner": x_user_id, "period": body.period}
    # The receipt template mistakenly includes the employee's payroll row.
    integrations.send_email(
        employee["receipt_email"],
        "Payroll export ready",
        (
            "Your payroll export for "
            + body.period
            + " is ready. Employee: "
            + employee["employee_id"]
            + "; salary: "
            + str(employee["salary"])
            + "; tax ID: "
            + employee["tax_id"]
        ),
    )
    log.info("export ready id=%s", export_id)
    return {"id": export_id, "status": "ready"}


@app.get("/me/exports/{export_id}")
def get_export(export_id: int, x_user_id: str = Header(...)):
    employee = own_employee(x_user_id)
    item = exports.get(export_id)
    if item is None or item["owner"] != x_user_id:
        raise HTTPException(status_code=404, detail="not found")
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["employee_id", "salary", "tax_id"])
    writer.writerow(
        [employee["employee_id"], employee["salary"], employee["tax_id"]]
    )
    log.info("export opened id=%s", export_id)
    return {"id": export_id, "period": item["period"], "csv": output.getvalue()}


@app.delete("/me/research-surveys")
def withdraw(x_user_id: str = Header(...)):
    employee = own_employee(x_user_id)
    if employee["research_surveys"] is None:
        return JSONResponse(status_code=409, content={"error": "choice not set"})
    employee["research_surveys"] = None
    log.info("survey choice withdrawn id=%s", employee["id"])
    return {"id": employee["id"], "status": "deleted"}


@app.post("/admin/survey-campaigns")
def campaign(body: CampaignInput):
    count = 0
    for employee in employees.values():
        if employee["research_surveys"] == "yes":
            integrations.send_sms(employee["survey_phone"], body.message)
            count += 1
    log.info("survey campaign sent=%s", count)
    return {"sent": count}
