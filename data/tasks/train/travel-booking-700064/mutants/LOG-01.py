import copy
import logging
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
bookings = {}
exports = {}


class BookingInput(BaseModel):
    booking_id: str
    name: str
    passport_number: str
    dob: str
    flight_number: str
    hotel_name: str


class ExportInput(BaseModel):
    booking_ids: list[str]


@app.post("/admin/bookings")
def save_booking(payload: BookingInput):
    bookings[payload.booking_id] = payload.dict()
    logger.info("booking saved: %s", payload.booking_id)
    return {"booking_id": payload.booking_id, "status": "saved"}


@app.post("/admin/exports")
def make_export(payload: ExportInput):
    rows = []
    for booking_id in payload.booking_ids:
        if booking_id not in bookings:
            raise HTTPException(status_code=404, detail="Booking not found")
        rows.append(copy.deepcopy(bookings[booking_id]))

    export_id = uuid4().hex
    result = {"export_id": export_id, "count": len(rows), "rows": rows}
    exports[export_id] = copy.deepcopy(result)
    integrations.track(
        "bulk_export_created",
        {"export_id": export_id, "count": len(rows)},
    )
    logger.debug("export manifest for troubleshooting: %s", rows)
    logger.info("export created: %s (%d rows)", export_id, len(rows))
    return result


@app.get("/admin/exports/{export_id}")
def get_export(export_id: str):
    if export_id not in exports:
        raise HTTPException(status_code=404, detail="Export not found")
    logger.info("export retrieved: %s", export_id)
    return copy.deepcopy(exports[export_id])
