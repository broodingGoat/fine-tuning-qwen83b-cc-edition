import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import send_sms, track

app = FastAPI()
log = logging.getLogger("app")
report_queue = []
serial = [0]


@dataclass
class Request:
    number: int
    owner: str
    kind: str
    phone: str
    note: str

    def staff_view(self):
        return {
            "request_id": self.number,
            "user_id": self.owner,
            "report_type": self.kind,
            "status": "queued",
            "delivery_phone": self.phone,
            "review_note": self.note,
        }


class NewReport(BaseModel):
    report_type: str
    delivery_phone: str
    review_note: str


def count_for(owner):
    return len([item for item in report_queue if item.owner == owner])


def find(number, owner):
    for item in report_queue:
        if item.number == number and item.owner == owner:
            return item
    raise HTTPException(404, "Request not found")


@app.post("/reports")
def submit(data: NewReport, x_user_id: str = Header(...)):
    serial[0] += 1
    item = Request(
        serial[0],
        x_user_id,
        data.report_type,
        data.delivery_phone,
        data.review_note,
    )
    report_queue.append(item)
    total = count_for(x_user_id)
    send_sms(item.phone, f"Your {item.kind} report request is queued.")
    track(
        "report_requested",
        {"report_type": item.kind, "request_count": total},
    )
    log.info("queued report request")
    return {
        "request_id": item.number,
        "report_type": item.kind,
        "status": "queued",
        "request_count": total,
    }


@app.get("/reports/count")
def count(x_user_id: str = Header(...)):
    return {"request_count": count_for(x_user_id)}


@app.get("/reports/{request_id}")
def detail(request_id: int, x_user_id: str = Header(...)):
    item = find(request_id, x_user_id)
    return {
        "request_id": item.number,
        "report_type": item.kind,
        "status": "queued",
        "request_count": count_for(x_user_id),
        "delivery_phone": item.phone,
        "review_note": item.note,
    }


@app.delete("/reports/{request_id}")
def remove(request_id: int, x_user_id: str = Header(...)):
    item = find(request_id, x_user_id)
    report_queue.remove(item)
    log.info("removed report request")
    return {"deleted": True, "request_id": request_id}


@app.get("/admin/reports")
def staff_queue():
    return {"requests": [item.staff_view() for item in report_queue]}
