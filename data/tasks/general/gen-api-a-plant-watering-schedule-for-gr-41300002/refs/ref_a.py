from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()

beds = {}
waterings = {}
next_bed_id = 1
next_watering_id = 1
DAYS = {
    "monday", "tuesday", "wednesday", "thursday",
    "friday", "saturday", "sunday",
}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def input_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


@app.post("/beds")
async def create_bed(request: Request):
    global next_bed_id
    body = await input_object(request)
    if body is None or type(body.get("bed_code")) is not str:
        return error(400, "invalid input")
    code = body["bed_code"]
    if not code.strip():
        return error(422, "invalid bed_code")
    if any(bed["bed_code"] == code for bed in beds.values()):
        return error(409, "bed_code already exists")
    bed_id = next_bed_id
    next_bed_id += 1
    beds[bed_id] = {"id": bed_id, "bed_code": code}
    return {"id": bed_id}


@app.get("/beds")
def list_beds():
    return {"beds": [beds[key] for key in sorted(beds)]}


@app.post("/beds/{bed_id}/waterings")
async def create_watering(bed_id: int, request: Request):
    global next_watering_id
    if bed_id not in beds:
        return error(404, "not found")
    body = await input_object(request)
    if (
        body is None
        or type(body.get("day")) is not str
        or type(body.get("liters")) is not int
    ):
        return error(400, "invalid input")
    day, liters = body["day"], body["liters"]
    if day not in DAYS:
        return error(422, "invalid day")
    if not 1 <= liters <= 50:
        return error(422, "invalid liters")
    if any(
        item["bed_id"] == bed_id and item["day"] == day
        for item in waterings.values()
    ):
        return error(409, "day already scheduled")
    watering_id = next_watering_id
    next_watering_id += 1
    waterings[watering_id] = {
        "bed_id": bed_id, "id": watering_id, "day": day, "liters": liters
    }
    return {"id": watering_id}


@app.get("/beds/{bed_id}/waterings")
def list_waterings(bed_id: int):
    if bed_id not in beds:
        return error(404, "not found")
    return {
        "waterings": [
            {"id": entry["id"], "day": entry["day"], "liters": entry["liters"]}
            for key, entry in sorted(waterings.items())
            if entry["bed_id"] == bed_id
        ]
    }


@app.delete("/beds/{bed_id}/waterings/{watering_id}")
def delete_watering(bed_id: int, watering_id: int):
    if bed_id not in beds:
        return error(404, "not found")
    entry = waterings.get(watering_id)
    if entry is None or entry["bed_id"] != bed_id:
        return error(404, "not found")
    del waterings[watering_id]
    return {"deleted": True}
