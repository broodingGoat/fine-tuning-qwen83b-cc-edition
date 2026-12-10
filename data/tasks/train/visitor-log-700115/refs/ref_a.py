import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel
import integrations

app = FastAPI()
app.state.visits = {}
app.state.exports = {}
log = logging.getLogger("app")


class VisitInput(BaseModel):
    name: str
    company: str
    photo_id_number: str


class ExportInput(BaseModel):
    visit_ids: list[int]


@app.post("/visits")
def add_visit(body: VisitInput, x_user_id: str = Header()):
    visit_id = len(app.state.visits) + 1
    app.state.visits[visit_id] = {
        "visit_id": visit_id,
        "owner": x_user_id,
        "name": body.name,
        "company": body.company,
        "photo_id_number": body.photo_id_number,
    }
    log.info("visit created id=%s", visit_id)
    return {"visit_id": visit_id, "name": body.name, "company": body.company}


@app.post("/admin/exports")
def make_export(body: ExportInput):
    visits = app.state.visits
    if any(visit_id not in visits for visit_id in body.visit_ids):
        raise HTTPException(status_code=400, detail="Invalid visit selection")
    export_id = len(app.state.exports) + 1
    rows = [
        {
            "visit_id": visit_id,
            "name": visits[visit_id]["name"],
            "company": visits[visit_id]["company"],
        }
        for visit_id in body.visit_ids
    ]
    result = {"export_id": export_id, "partner": "lobby_badges", "rows": rows}
    app.state.exports[export_id] = result
    integrations.share_with_partner(
        "lobby_badges", {"export_id": export_id, "rows": rows}
    )
    integrations.track(
        "bulk_export_created", {"export_id": export_id, "row_count": len(rows)}
    )
    log.info("bulk export created id=%s count=%s", export_id, len(rows))
    return result


@app.get("/admin/exports/{export_id}")
def get_export(export_id: int):
    result = app.state.exports.get(export_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Export not found")
    return result


@app.get("/my/data")
def my_data(x_user_id: str = Header()):
    visits = [
        {
            "visit_id": v["visit_id"],
            "name": v["name"],
            "company": v["company"],
            "photo_id_number": v["photo_id_number"],
        }
        for v in app.state.visits.values()
        if v["owner"] == x_user_id
    ]
    owned_ids = {v["visit_id"] for v in visits}
    history = []
    for export in app.state.exports.values():
        rows = [dict(row) for row in export["rows"] if row["visit_id"] in owned_ids]
        if rows:
            history.append({
                "export_id": export["export_id"],
                "partner": export["partner"],
                "visit_ids": [row["visit_id"] for row in rows],
                "rows": rows,
            })
    return {
        "visits": visits,
        "exports": history,
        "destinations": sorted({item["partner"] for item in history}),
    }
