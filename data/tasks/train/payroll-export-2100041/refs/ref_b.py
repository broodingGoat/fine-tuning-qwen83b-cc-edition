import csv
from io import StringIO
import logging

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictInt, StrictStr

import integrations

app = FastAPI()
logger = logging.getLogger("app")
employees = {}
choices = {}
snapshots = {}
next_profile = 1
next_export = 1


class PayrollProfile(BaseModel):
    employee_id: StrictStr
    salary: StrictInt
    tax_id: StrictStr
    work_email: StrictStr
    payroll_alert_phone: StrictStr
    pay_cycle: StrictStr


class Preference(BaseModel):
    partner_offers: StrictBool


class ExportRequest(BaseModel):
    period: StrictStr


class CampaignRequest(BaseModel):
    campaign: StrictStr


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exception: RequestValidationError):
    return error(422, "invalid request")


@app.post("/me/payroll-profile", status_code=201)
def add_profile(data: PayrollProfile, x_user_id: str | None = Header(None)):
    global next_profile
    if not x_user_id:
        return error(422, "invalid request")
    if data.pay_cycle not in {"weekly", "monthly"}:
        return error(422, "invalid pay_cycle")
    if x_user_id in employees:
        return error(409, "profile already exists")
    profile_id = str(next_profile)
    next_profile += 1
    employees[x_user_id] = (profile_id, data)
    logger.info("payroll profile created")
    return {"id": profile_id}


@app.put("/me/preferences")
def set_preference(data: Preference, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return error(422, "invalid request")
    if x_user_id not in employees:
        return error(409, "profile required")
    choices[x_user_id] = data.partner_offers
    logger.info("partner preference updated")
    return {"partner_offers": data.partner_offers}


@app.post("/admin/exports", status_code=201)
def make_export(data: ExportRequest):
    global next_export
    stream = StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(["employee_id", "salary", "tax_id"])
    for _, payroll in employees.values():
        writer.writerow([payroll.employee_id, payroll.salary, payroll.tax_id])
    export_id = str(next_export)
    next_export += 1
    snapshots[export_id] = (data.period, stream.getvalue())
    logger.info("payroll export created")
    return {"id": export_id}


@app.get("/admin/exports/{export_id}")
def read_export(export_id: str):
    saved = snapshots.get(export_id)
    if saved is None:
        return error(404, "export not found")
    logger.info("payroll export retrieved")
    return {"id": export_id, "period": saved[0], "csv": saved[1]}


@app.post("/admin/partner-offers")
def run_campaign(data: CampaignRequest):
    sent = 0
    for user_id, (_, payroll) in employees.items():
        if choices.get(user_id) is True:
            integrations.share_with_partner(
                "perks",
                {"email": payroll.work_email, "campaign": data.campaign},
            )
            sent += 1
    logger.info("partner campaign run")
    return {"sent": sent}
