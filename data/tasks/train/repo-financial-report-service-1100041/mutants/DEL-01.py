import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")
app.state.requests = {}
app.state.next_request_id = 1


class ReportInput(BaseModel):
    report_type: str
    delivery_phone: str
    review_note: str


def owned_request(request_id, user_id):
    record = app.state.requests.get(request_id)
    if (
        record is None
        or record["user_id"] != user_id
        or record.get("removed", False)
    ):
        raise HTTPException(status_code=404, detail="Request not found")
    return record


def current_count(user_id):
    return sum(
        record["user_id"] == user_id and not record.get("removed", False)
        for record in app.state.requests.values()
    )


@app.post("/reports")
def request_report(body: ReportInput, x_user_id: str = Header(...)):
    request_id = app.state.next_request_id
    app.state.next_request_id += 1
    app.state.requests[request_id] = {
        "request_id": request_id,
        "user_id": x_user_id,
        "report_type": body.report_type,
        "status": "queued",
        "delivery_phone": body.delivery_phone,
        "review_note": body.review_note,
    }
    count = current_count(x_user_id)
    integrations.send_sms(
        body.delivery_phone,
        f"Your {body.report_type} report request is queued.",
    )
    integrations.track(
        "report_requested",
        {"report_type": body.report_type, "request_count": count},
    )
    logger.info("report request queued")
    return {
        "request_id": request_id,
        "report_type": body.report_type,
        "status": "queued",
        "request_count": count,
    }


@app.get("/reports/count")
def report_count(x_user_id: str = Header(...)):
    return {"request_count": current_count(x_user_id)}


@app.get("/reports/{request_id}")
def get_report(request_id: int, x_user_id: str = Header(...)):
    record = owned_request(request_id, x_user_id)
    return {
        "request_id": request_id,
        "report_type": record["report_type"],
        "status": record["status"],
        "request_count": current_count(x_user_id),
        "delivery_phone": record["delivery_phone"],
        "review_note": record["review_note"],
    }


@app.delete("/reports/{request_id}")
def delete_report(request_id: int, x_user_id: str = Header(...)):
    record = owned_request(request_id, x_user_id)
    record["removed"] = True
    logger.info("report request removed")
    return {"deleted": True, "request_id": request_id}


@app.get("/admin/reports")
def staff_reports():
    return {
        "requests": [
            {
                "request_id": record["request_id"],
                "user_id": record["user_id"],
                "report_type": record["report_type"],
                "status": record["status"],
                "delivery_phone": record["delivery_phone"],
                "review_note": record["review_note"],
            }
            for record in app.state.requests.values()
        ]
    }
