import logging
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
app.state.people = {}
app.state.records = {}
app.state.access = {}
logger = logging.getLogger("app")


class Staff(BaseModel):
    staff_id: str
    display_name: str
    work_email: str


class Chart(BaseModel):
    chart_id: str
    owner_staff_id: str
    patient_name: str
    ward: str
    birth_date: str
    emergency_contact_phone: str
    clinical_note: str


class Changes(BaseModel):
    ward: str | None = None
    clinical_note: str | None = None


class Delegation(BaseModel):
    staff_id: str
    level: Literal["view", "edit"]


def current_staff(header):
    if header is None or header not in app.state.people:
        raise HTTPException(status_code=401, detail="Identity required")
    return header


def record_for(chart_id, header, operation):
    caller = current_staff(header)
    record = app.state.records.get(chart_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Chart unavailable")
    if caller == record.owner_staff_id:
        return record
    level = app.state.access.get(chart_id, {}).get(caller)
    if operation == "read" and level in ("view", "edit"):
        return record
    if operation == "write" and level == "edit":
        return record
    raise HTTPException(status_code=404, detail="Chart unavailable")


@app.post("/admin/reset")
def clear_all():
    app.state.people = {}
    app.state.records = {}
    app.state.access = {}
    logger.info("reset")
    return {"status": "reset"}


@app.post("/admin/staff")
def register_staff(item: Staff):
    app.state.people[item.staff_id] = item
    logger.info("staff created")
    return {"staff_id": item.staff_id, "display_name": item.display_name}


@app.post("/admin/charts")
def register_chart(item: Chart):
    if item.owner_staff_id not in app.state.people:
        raise HTTPException(404, "Staff unavailable")
    app.state.records[item.chart_id] = item
    app.state.access[item.chart_id] = {}
    logger.info("chart created")
    return {"chart_id": item.chart_id, "owner_staff_id": item.owner_staff_id}


@app.get("/charts")
def dashboard(x_user_id: str | None = Header(default=None)):
    caller = current_staff(x_user_id)
    entries = []
    for chart_id, record in app.state.records.items():
        delegated = app.state.access.get(chart_id, {}).get(caller)
        if record.owner_staff_id == caller or delegated in ("view", "edit"):
            entries.append(
                {
                    "chart_id": chart_id,
                    "patient_name": record.patient_name,
                    "ward": record.ward,
                }
            )
    logger.info("charts listed")
    return entries


@app.get("/charts/{chart_id}")
def detail(chart_id: str, x_user_id: str | None = Header(default=None)):
    record = record_for(chart_id, x_user_id, "read")
    logger.info("chart viewed")
    return record.model_dump()


@app.patch("/charts/{chart_id}")
def change(
    chart_id: str, changes: Changes, x_user_id: str | None = Header(default=None)
):
    record = record_for(chart_id, x_user_id, "write")
    if changes.ward is not None:
        record.ward = changes.ward
    if changes.clinical_note is not None:
        record.clinical_note = changes.clinical_note
    logger.info("chart updated")
    return {
        "chart_id": chart_id,
        "ward": record.ward,
        "clinical_note": record.clinical_note,
    }


@app.put("/charts/{chart_id}/delegates")
def grant(
    chart_id: str, delegation: Delegation, x_user_id: str | None = Header(default=None)
):
    record_for(chart_id, x_user_id, "grant")
    if delegation.staff_id not in app.state.people:
        raise HTTPException(404, "Staff unavailable")
    app.state.access.setdefault(chart_id, {})[delegation.staff_id] = delegation.level
    logger.info("delegation updated")
    return {
        "chart_id": chart_id,
        "staff_id": delegation.staff_id,
        "level": delegation.level,
    }
