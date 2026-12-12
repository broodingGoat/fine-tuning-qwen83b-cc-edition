import json

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()

VALID_DAYS = frozenset(
    "monday tuesday wednesday thursday friday saturday sunday".split()
)


class Greenhouse:
    def __init__(self):
        self.beds = []
        self.entries = []
        self.bed_codes = set()

    def add_bed(self, code):
        record = {"id": len(self.beds) + 1, "bed_code": code}
        self.beds.append(record)
        self.bed_codes.add(code)
        return record["id"]

    def has_bed(self, bed_id):
        return 0 < bed_id <= len(self.beds)

    def for_bed(self, bed_id):
        return [
            entry for entry in self.entries
            if entry["bed_id"] == bed_id and entry["active"]
        ]

    def add_watering(self, bed_id, day, liters):
        entry = {
            "id": len(self.entries) + 1,
            "bed_id": bed_id,
            "day": day,
            "liters": liters,
            "active": True,
        }
        self.entries.append(entry)
        return entry["id"]

    def remove_watering(self, bed_id, watering_id):
        if 0 < watering_id <= len(self.entries):
            entry = self.entries[watering_id - 1]
            if entry["bed_id"] == bed_id and entry["active"]:
                entry["active"] = False
                return True
        return False


greenhouse = Greenhouse()


def failure(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def read_fields(request, types):
    try:
        body = json.loads(await request.body())
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(body, dict):
        return None
    if any(type(body.get(key)) is not expected for key, expected in types.items()):
        return None
    return body


@app.post("/beds")
async def post_bed(request: Request):
    fields = await read_fields(request, {"bed_code": str})
    if fields is None:
        return failure(400, "invalid input")
    code = fields["bed_code"]
    if not code.strip():
        return failure(422, "invalid bed_code")
    if code in greenhouse.bed_codes:
        return failure(409, "bed_code already exists")
    return {"id": greenhouse.add_bed(code)}


@app.get("/beds")
def get_beds():
    return {"beds": list(greenhouse.beds)}


@app.post("/beds/{bed_id}/waterings")
async def post_watering(bed_id: int, request: Request):
    if not greenhouse.has_bed(bed_id):
        return failure(404, "not found")
    fields = await read_fields(request, {"day": str, "liters": int})
    if fields is None:
        return failure(400, "invalid input")
    if fields["day"] not in VALID_DAYS:
        return failure(422, "invalid day")
    if fields["liters"] < 1 or fields["liters"] > 50:
        return failure(422, "invalid liters")
    if any(
        entry["day"] == fields["day"]
        for entry in greenhouse.for_bed(bed_id)
    ):
        return failure(409, "day already scheduled")
    return {
        "id": greenhouse.add_watering(
            bed_id, fields["day"], fields["liters"]
        )
    }


@app.get("/beds/{bed_id}/waterings")
def get_waterings(bed_id: int):
    if not greenhouse.has_bed(bed_id):
        return failure(404, "not found")
    return {
        "waterings": [
            {"id": entry["id"], "day": entry["day"], "liters": entry["liters"]}
            for entry in greenhouse.for_bed(bed_id)
        ]
    }


@app.delete("/beds/{bed_id}/waterings/{watering_id}")
def remove_watering(bed_id: int, watering_id: int):
    if not greenhouse.has_bed(bed_id):
        return failure(404, "not found")
    if not greenhouse.remove_watering(bed_id, watering_id):
        return failure(404, "not found")
    return {"deleted": True}
