import logging
from datetime import date

from fastapi import FastAPI, HTTPException, Request


app = FastAPI()
log = logging.getLogger("app")
REQUIRED = frozenset({
    "donor_name", "blood_type", "dob", "contact_phone",
    "donor_card_number", "appointment_note",
})
TYPES = frozenset("A+ A- B+ B- AB+ AB- O+ O-".split())


class DonorBook:
    def __init__(self):
        self.entries = {}
        self.sequence = 0

    def add_batch(self, rows):
        for row in rows:
            self.sequence += 1
            self.entries[self.sequence] = dict(id=self.sequence, **row)

    def find(self, number):
        return self.entries.get(number)

    def index(self):
        return [
            {key: entry[key] for key in ("id", "donor_name", "blood_type")}
            for entry in self.entries.values()
        ]


book = DonorBook()


def parse_batch(data):
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        raise HTTPException(400, "Invalid import")
    cleaned = []
    for row in data["rows"]:
        if not isinstance(row, dict) or not REQUIRED.issubset(row):
            raise HTTPException(400, "Invalid import")
        fields = {field: row[field] for field in REQUIRED}
        if any(type(value) is not str for value in fields.values()):
            raise HTTPException(400, "Invalid import")
        if fields["blood_type"] not in TYPES:
            raise HTTPException(400, "Invalid import")
        try:
            parsed = date.fromisoformat(fields["dob"])
            if parsed.isoformat() != fields["dob"]:
                raise ValueError()
        except ValueError:
            raise HTTPException(400, "Invalid import")
        cleaned.append(fields)
    return cleaned


@app.post("/admin/import-donors")
async def upload(request: Request):
    try:
        data = await request.json()
    except (UnicodeError, ValueError):
        raise HTTPException(400, "Invalid import")
    batch = parse_batch(data)
    book.add_batch(batch)
    log.info("donor batch imported")
    return {"imported": len(batch)}


@app.get("/admin/donors")
async def index():
    log.debug("donor index requested")
    return {"donors": book.index()}


@app.get("/admin/donors/{donor_id}")
async def detail(donor_id: int):
    entry = book.find(donor_id)
    if entry is None:
        raise HTTPException(404, "Not found")
    log.debug("donor detail requested")
    return dict(entry)
