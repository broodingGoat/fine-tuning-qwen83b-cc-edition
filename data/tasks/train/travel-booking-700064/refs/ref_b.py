import logging
from copy import deepcopy
from uuid import uuid4

from fastapi import Body, FastAPI, HTTPException

import integrations


app = FastAPI()
events = logging.getLogger("app")
booking_store: dict[str, dict] = {}
export_store: dict[str, dict] = {}

BOOKING_FIELDS = (
    "booking_id",
    "name",
    "passport_number",
    "dob",
    "flight_number",
    "hotel_name",
)


@app.post("/admin/bookings")
async def put_booking(data: dict = Body(...)):
    entry = {field: data[field] for field in BOOKING_FIELDS}
    booking_store[entry["booking_id"]] = entry
    events.info("saved booking %s", entry["booking_id"])
    return {"booking_id": entry["booking_id"], "status": "saved"}


@app.post("/admin/exports")
async def build_manifest(data: dict = Body(...)):
    requested = data["booking_ids"]
    if any(key not in booking_store for key in requested):
        raise HTTPException(404, "Booking not found")

    manifest = [deepcopy(booking_store[key]) for key in requested]
    key = uuid4().hex
    export_store[key] = {
        "export_id": key,
        "count": len(manifest),
        "rows": manifest,
    }
    integrations.track(
        event="bulk_export_created",
        properties={"export_id": key, "count": len(manifest)},
    )
    events.info("created export %s", key)
    return deepcopy(export_store[key])


@app.get("/admin/exports/{export_id}")
async def read_manifest(export_id: str):
    snapshot = export_store.get(export_id)
    if snapshot is None:
        raise HTTPException(404, "Export not found")
    events.info("opened export %s", export_id)
    return deepcopy(snapshot)
