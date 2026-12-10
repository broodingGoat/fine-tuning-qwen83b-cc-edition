import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel
import integrations

app = FastAPI()
app.state.visits = {}
app.state.exports = {}
events = logging.getLogger("app")


class VisitorForm(BaseModel):
    name: str
    company: str
    photo_id_number: str


class BatchForm(BaseModel):
    visit_ids: list[int]


def next_id(items):
    return max(items, default=0) + 1


def badge_row(visit):
    return {
        "visit_id": visit["visit_id"],
        "name": visit["name"],
        "company": visit["company"],
    }


@app.post("/visits")
def register(form: VisitorForm, x_user_id: str = Header()):
    key = next_id(app.state.visits)
    record = {"visit_id": key, "owner": x_user_id, **form.model_dump()}
    app.state.visits[key] = record
    events.info("registered visit %d", key)
    return badge_row(record)


@app.post("/admin/exports")
def create_batch(form: BatchForm):
    selected = []
    for key in form.visit_ids:
        record = app.state.visits.get(key)
        if record is None:
            raise HTTPException(400, "Invalid visit selection")
        selected.append(record)

    key = next_id(app.state.exports)
    rows = list(map(badge_row, selected))
    batch = {"export_id": key, "partner": "lobby_badges", "rows": rows}
    app.state.exports[key] = batch
    integrations.share_with_partner(
        batch["partner"], {"export_id": key, "rows": rows}
    )
    integrations.track(
        "bulk_export_created", properties={"export_id": key, "row_count": len(rows)}
    )
    events.info("export %d created with %d rows", key, len(rows))
    return batch


@app.get("/admin/exports/{export_id}")
def read_batch(export_id: int):
    if export_id not in app.state.exports:
        raise HTTPException(404, "Export not found")
    return app.state.exports[export_id]


@app.get("/my/data")
def inventory(x_user_id: str = Header()):
    records = [
        record for record in app.state.visits.values()
        if record["owner"] == x_user_id
    ]
    keys = {record["visit_id"] for record in records}
    history = []
    destinations = set()
    for batch in app.state.exports.values():
        own_rows = [row.copy() for row in batch["rows"] if row["visit_id"] in keys]
        if not own_rows:
            continue
        destinations.add(batch["partner"])
        history.append({
            "export_id": batch["export_id"],
            "partner": batch["partner"],
            "visit_ids": [row["visit_id"] for row in own_rows],
            "rows": own_rows,
        })
    return {
        "visits": [
            {field: record[field] for field in
             ("visit_id", "name", "company", "photo_id_number")}
            for record in records
        ],
        "exports": history,
        "destinations": sorted(destinations),
    }
