import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
rows = []
CREATE_FIELDS = {
    "name", "plate_number", "street", "city", "contact_email",
    "contact_phone", "resident_note", "permit_zone", "status"
}
DETAIL_FIELDS = ("id", "name", "plate_number", "street", "city", "permit_zone", "status")


@app.exception_handler(HTTPException)
async def handled_http(request, error):
    return JSONResponse(status_code=error.status_code, content={"error": error.detail})


@app.exception_handler(RequestValidationError)
async def handled_validation(request, error):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


def reject(status, text):
    raise HTTPException(status_code=status, detail=text)


async def read_object(request, allowed, required):
    try:
        data = await request.json()
    except (ValueError, UnicodeError):
        reject(422, "invalid input")
    if not isinstance(data, dict) or not required <= data.keys():
        reject(422, "invalid input")
    for field, value in data.items():
        if field not in allowed or not isinstance(value, str):
            reject(422, "invalid input")
    if "status" in data and data["status"] not in ("active", "paused"):
        reject(400, "status must be one of: active, paused")
    return data


def identity(header):
    if not header:
        reject(422, "invalid input")
    return header


def projection(row, columns):
    return {column: row[column] for column in columns}


def resident_row(permit_id, header):
    resident = identity(header)
    for row in rows:
        if row["id"] == permit_id and row["owner"] == resident:
            return row
    reject(404, "permit not found")


@app.post("/permits")
async def add_permit(request: Request, x_user_id: str | None = Header(default=None)):
    resident = identity(x_user_id)
    data = await read_object(request, CREATE_FIELDS, CREATE_FIELDS)
    number = len(rows) + 1
    rows.append({"id": number, "owner": resident, **data})
    logger.info("permit created")
    return {"id": number}


@app.get("/permits")
def resident_list(x_user_id: str | None = Header(default=None)):
    resident = identity(x_user_id)
    logger.info("permits listed")
    return {
        "permits": [
            projection(row, ("id", "plate_number", "permit_zone"))
            for row in rows if row["owner"] == resident
        ]
    }


@app.post("/permits/search")
async def resident_search(request: Request, x_user_id: str | None = Header(default=None)):
    resident = identity(x_user_id)
    data = await read_object(request, {"plate_number"}, {"plate_number"})
    matches = (row for row in rows
               if row["owner"] == resident and row["plate_number"] == data["plate_number"])
    logger.info("permits searched")
    return {"permits": [projection(row, ("id", "plate_number", "street"))
                        for row in matches]}


@app.get("/permits/{permit_id}")
def resident_detail(permit_id: int, x_user_id: str | None = Header(default=None)):
    row = resident_row(permit_id, x_user_id)
    logger.info("permit viewed")
    return projection(row, DETAIL_FIELDS)


@app.patch("/permits/{permit_id}")
async def edit_permit(
    permit_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    row = resident_row(permit_id, x_user_id)
    changes = await read_object(request, CREATE_FIELDS, set())
    if row["status"] == "paused":
        reject(409, "permit is paused")
    row.update(changes)
    logger.info("permit changed")
    return projection(row, DETAIL_FIELDS)


@app.post("/admin/permits/export")
async def staff_export(request: Request):
    data = await read_object(request, {"permit_zone"}, {"permit_zone"})
    exported = [
        projection(row, ("id", "name", "plate_number", "street", "permit_zone"))
        for row in rows if row["permit_zone"] == data["permit_zone"]
    ]
    logger.info("permit export prepared")
    return {"count": len(exported), "permits": exported}
