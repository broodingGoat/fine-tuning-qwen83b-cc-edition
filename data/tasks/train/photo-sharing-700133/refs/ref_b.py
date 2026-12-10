import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


app = FastAPI()
events = logging.getLogger("app")


@app.exception_handler(RequestValidationError)
async def bad_path_or_body(request, exc):
    return JSONResponse({"detail": "Invalid photo input"}, status_code=400)


class PhotoArchive:
    def __init__(self):
        self.entries = []
        self.next_number = 1

    def save(self, member, values):
        number = self.next_number
        self.next_number += 1
        self.entries.append({"number": number, "member": member, "values": values})
        return number

    def find(self, number, member):
        for entry in self.entries:
            if entry["number"] == number and entry["member"] == member:
                return entry
        raise HTTPException(404, "Photo not found")

    @staticmethod
    def card(entry):
        values = entry["values"]
        return dict(
            photo_id=entry["number"],
            photo_title=values["photo_title"],
            geotag=values["geotag"],
            face_names=values["face_names"][:],
        )


archive = PhotoArchive()


def member_of(request):
    member = request.headers.get("X-User-Id")
    if not member:
        raise HTTPException(401, "Authentication required")
    return member


async def read_values(request, creating):
    keys = (
        (
            "photo_title",
            "geotag",
            "face_names",
            "family_notes",
            "contributor_email",
            "event_contact_phone",
            "event_date",
        )
        if creating
        else ("photo_title", "geotag", "face_names")
    )
    try:
        payload = await request.json()
        values = {key: payload[key] for key in keys}
        valid = (
            isinstance(payload, dict)
            and all(isinstance(values[key], str) for key in keys if key != "face_names")
            and isinstance(values["face_names"], list)
            and all(isinstance(name, str) for name in values["face_names"])
            and bool(values["photo_title"].strip())
        )
        if not valid:
            raise ValueError()
    except (ValueError, KeyError, TypeError, AttributeError, UnicodeDecodeError):
        raise HTTPException(400, "Invalid photo input")
    return values


@app.post("/photos")
async def create(request: Request):
    member = member_of(request)
    values = await read_values(request, creating=True)
    number = archive.save(member, values)
    events.info("created photo")
    return {"photo_id": number, "photo_title": values["photo_title"]}


@app.get("/photos/{photo_id}")
async def get(photo_id: int, request: Request):
    entry = archive.find(photo_id, member_of(request))
    events.info("viewed photo")
    return archive.card(entry)


@app.patch("/photos/{photo_id}")
async def change(photo_id: int, request: Request):
    member = member_of(request)
    values = await read_values(request, creating=False)
    entry = archive.find(photo_id, member)
    entry["values"].update(values)
    events.info("updated photo")
    return archive.card(entry)
