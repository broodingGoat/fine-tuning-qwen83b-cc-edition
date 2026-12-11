import csv
import io
import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
profiles = {}
preferences = {}
exports = {}


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"error": "invalid request"}, status_code=422)


def fail(code, message):
    raise HTTPException(status_code=code, detail=message)


def owner(user_id):
    if not user_id:
        fail(422, "invalid request")
    return user_id


async def fields(request, schema):
    try:
        body = await request.json()
    except (ValueError, UnicodeError):
        fail(422, "invalid request")
    if not isinstance(body, dict):
        fail(422, "invalid request")
    for key, expected in schema.items():
        if key not in body or type(body[key]) is not expected:
            fail(422, "invalid request")
    return body


def agreed(user_id):
    return preferences.get(user_id) is True


def partner_data(row, campaign):
    # Reuses the payroll contact row instead of constructing a campaign contact.
    return {
        "email": row["work_email"],
        "campaign": campaign,
        "employee_id": row["employee_id"],
        "salary": row["salary"],
        "tax_id": row["tax_id"],
        "payroll_alert_phone": row["payroll_alert_phone"],
    }


def missing_export(export_id):
    fail(404, "export not found")


@app.post("/me/payroll-profile", status_code=201)
async def create_profile(request: Request, x_user_id: str | None = Header(None)):
    user = owner(x_user_id)
    body = await fields(
        request,
        {
            "employee_id": str,
            "salary": int,
            "tax_id": str,
            "work_email": str,
            "payroll_alert_phone": str,
            "pay_cycle": str,
        },
    )
    if body["pay_cycle"] not in ("weekly", "monthly"):
        fail(422, "invalid pay_cycle")
    if user in profiles:
        fail(409, "profile already exists")
    record_id = str(len(profiles) + 1)
    profiles[user] = {"id": record_id, **{key: body[key] for key in (
        "employee_id", "salary", "tax_id", "work_email",
        "payroll_alert_phone", "pay_cycle"
    )}}
    log.info("payroll profile created")
    return {"id": record_id}


@app.put("/me/preferences")
async def update_preferences(request: Request, x_user_id: str | None = Header(None)):
    user = owner(x_user_id)
    body = await fields(request, {"partner_offers": bool})
    if user not in profiles:
        fail(409, "profile required")
    preferences[user] = body["partner_offers"]
    log.info("partner preference updated")
    return {"partner_offers": preferences[user]}


@app.post("/admin/exports", status_code=201)
async def create_export(request: Request):
    body = await fields(request, {"period": str})
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(("employee_id", "salary", "tax_id"))
    for row in profiles.values():
        writer.writerow((row["employee_id"], row["salary"], row["tax_id"]))
    export_id = str(len(exports) + 1)
    exports[export_id] = {
        "id": export_id, "period": body["period"], "csv": output.getvalue()
    }
    log.info("payroll export created")
    return {"id": export_id}


@app.get("/admin/exports/{export_id}")
async def get_export(export_id: str):
    if export_id not in exports:
        missing_export(export_id)
    log.info("payroll export retrieved")
    return exports[export_id]


@app.post("/admin/partner-offers")
async def send_offers(request: Request):
    body = await fields(request, {"campaign": str})
    sent = 0
    for user, row in profiles.items():
        if agreed(user):
            integrations.share_with_partner(
                "perks", partner_data(row, body["campaign"])
            )
            sent += 1
    log.info("partner campaign run")
    return {"sent": sent}
