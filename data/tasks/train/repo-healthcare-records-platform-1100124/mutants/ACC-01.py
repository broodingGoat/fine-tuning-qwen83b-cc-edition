import logging
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
staff = {}
charts = {}
delegations = {}


class StaffInput(BaseModel):
    staff_id: str
    display_name: str
    work_email: str


class ChartInput(BaseModel):
    chart_id: str
    owner_staff_id: str
    patient_name: str
    ward: str
    birth_date: str
    emergency_contact_phone: str
    clinical_note: str


class ChartChange(BaseModel):
    ward: str | None = None
    clinical_note: str | None = None


class DelegateInput(BaseModel):
    staff_id: str
    level: Literal["view", "edit"]


def identity(user):
    if not user or user not in staff:
        raise HTTPException(401, "Identity required")
    return user


def permitted(chart_id, user, action="view"):
    user = identity(user)
    chart = charts.get(chart_id)
    if chart is None or (
        chart["owner_staff_id"] != user
        and (
            action == "grant"
            or delegations.get((chart_id, user))
            not in (("view", "edit") if action == "view" else ("edit",))
        )
    ):
        raise HTTPException(404, "Chart unavailable")
    return chart


@app.post("/admin/reset")
def reset():
    staff.clear()
    charts.clear()
    delegations.clear()
    log.info("reset")
    return {"status": "reset"}


@app.post("/admin/staff")
def add_staff(data: StaffInput):
    staff[data.staff_id] = data.model_dump()
    log.info("staff created")
    return {"staff_id": data.staff_id, "display_name": data.display_name}


@app.post("/admin/charts")
def add_chart(data: ChartInput):
    if data.owner_staff_id not in staff:
        raise HTTPException(404, "Staff unavailable")
    charts[data.chart_id] = data.model_dump()
    log.info("chart created")
    return {"chart_id": data.chart_id, "owner_staff_id": data.owner_staff_id}


@app.get("/charts")
def list_charts(x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    result = [
        {
            "chart_id": chart["chart_id"],
            "patient_name": chart["patient_name"],
            "ward": chart["ward"],
        }
        for chart in charts.values()
        if chart["owner_staff_id"] == user
        or delegations.get((chart["chart_id"], user)) in ("view", "edit")
    ]
    log.info("charts listed")
    return result


@app.get("/charts/{chart_id}")
def get_chart(chart_id: str, x_user_id: str | None = Header(default=None)):
    identity(x_user_id)
    chart = charts.get(chart_id)
    if chart is None:
        raise HTTPException(404, "Chart unavailable")
    log.info("chart viewed")
    return {
        key: chart[key]
        for key in (
            "chart_id",
            "owner_staff_id",
            "patient_name",
            "ward",
            "birth_date",
            "emergency_contact_phone",
            "clinical_note",
        )
    }


@app.patch("/charts/{chart_id}")
def update_chart(
    chart_id: str, data: ChartChange, x_user_id: str | None = Header(default=None)
):
    chart = permitted(chart_id, x_user_id, "edit")
    for field in ("ward", "clinical_note"):
        value = getattr(data, field)
        if value is not None:
            chart[field] = value
    log.info("chart updated")
    return {
        "chart_id": chart_id,
        "ward": chart["ward"],
        "clinical_note": chart["clinical_note"],
    }


@app.put("/charts/{chart_id}/delegates")
def delegate(
    chart_id: str, data: DelegateInput, x_user_id: str | None = Header(default=None)
):
    permitted(chart_id, x_user_id, "grant")
    if data.staff_id not in staff:
        raise HTTPException(404, "Staff unavailable")
    delegations[(chart_id, data.staff_id)] = data.level
    log.info("delegation updated")
    return {"chart_id": chart_id, "staff_id": data.staff_id, "level": data.level}
