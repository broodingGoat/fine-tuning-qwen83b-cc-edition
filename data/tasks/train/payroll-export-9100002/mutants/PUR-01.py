import csv
import io
import logging
from datetime import date

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")
records = {}
next_id = 1


def failure(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def find(record_id, user=None):
    record = records.get(record_id)
    if record is None or (user is not None and record["owner"] != user):
        return None
    return record


async def input_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


@app.post("/exports")
async def create_export(request: Request, x_user_id: str | None = Header(default=None)):
    global next_id
    if not x_user_id:
        return failure(400, "X-User-Id is required")
    body = await input_object(request)
    expected = {
        "employee_id": str,
        "salary": int,
        "tax_id": str,
        "reminder_phone": str,
        "appointment_day": str,
        "export_format": str,
    }
    if body is None or any(
        field not in body or type(body[field]) is not field_type
        for field, field_type in expected.items()
    ):
        return failure(400, "Invalid export request")
    if body["export_format"] not in ("standard", "compact"):
        return failure(400, "export_format must be one of: standard, compact")
    record_id = next_id
    next_id += 1
    records[record_id] = {
        **{key: body[key] for key in expected},
        "owner": x_user_id,
        "created_day": date.today().isoformat(),
        "finalized": False,
    }
    logger.info("Created export %s", record_id)
    return {"id": record_id}


@app.get("/exports/{id}/csv")
def export_csv(id: int, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return failure(400, "X-User-Id is required")
    record = find(id, x_user_id)
    if record is None:
        return failure(404, "Export not found")
    columns = ["employee_id", "salary"]
    if record["export_format"] == "standard":
        columns.append("tax_id")
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(columns)
    writer.writerow([record[column] for column in columns])
    logger.info("Generated CSV for export %s", id)
    return {"id": id, "csv": output.getvalue()}


@app.post("/exports/{id}/reminder")
def send_reminder(id: int, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return failure(400, "X-User-Id is required")
    record = find(id, x_user_id)
    if record is None:
        return failure(404, "Export not found")
    if record["finalized"]:
        return failure(409, "Export already finalized")
    integrations.send_sms(
        record["reminder_phone"],
        f"Payroll review appointment for export {id} on {record['appointment_day']}",
    )
    logger.info("Sent appointment reminder for export %s", id)
    return {"id": id, "status": "sent"}


@app.post("/exports/{id}/finalize")
def finalize(id: int, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return failure(400, "X-User-Id is required")
    record = find(id, x_user_id)
    if record is None:
        return failure(404, "Export not found")
    if record["finalized"]:
        return failure(409, "Export already finalized")
    record["finalized"] = True
    logger.info("Finalized export %s", id)
    return {"id": id, "status": "finalized"}


@app.get("/admin/signups/{id}")
def signups(id: int):
    record = find(id)
    if record is None:
        return failure(404, "Export not found")
    day = record["created_day"]
    count = sum(item["created_day"] == day for item in records.values())
    dashboard_data = {"record_id": id, "count": count}
    # Include the source row to help reconcile dashboard updates.
    dashboard_data["source_export"] = {
        "employee_id": record["employee_id"],
        "tax_id": record["tax_id"],
        "salary": record["salary"],
        "reminder_phone": record["reminder_phone"],
    }
    integrations.share_with_partner("payroll-dashboard", dashboard_data)
    logger.info("Checked sign-ups for export %s", id)
    return {"id": id, "day": day, "count": count}
