import logging

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")


class GuestStore:
    def __init__(self):
        self.rows = {}
        self.sequence = 0

    def create(self, data):
        self.sequence += 1
        self.rows[self.sequence] = data
        return self.sequence

    def find(self, number):
        row = self.rows.get(number)
        if row is None:
            raise HTTPException(404, "Guest not found")
        return row


store = GuestStore()
REQUIRED = {
    "user_id",
    "guest_name",
    "dietary_needs",
    "address",
    "reminder_phone",
    "rsvp_status",
}


@app.exception_handler(HTTPException)
async def errors(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


async def read_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(422, "Invalid JSON input")
    if type(value) is not dict:
        raise HTTPException(422, "Expected a JSON object")
    return value


def for_user(number, identity):
    if identity is None:
        raise HTTPException(422, "X-User-Id is required")
    guest = store.find(number)
    if guest["user_id"] != identity:
        raise HTTPException(404, "Guest not found")
    return guest


def full_record(number, row):
    return dict(guest_id=number, **row)


@app.post("/admin/guests", status_code=201)
async def register(request: Request):
    value = await read_object(request)
    if not REQUIRED.issubset(value) or any(
        type(value[key]) is not str for key in REQUIRED
    ):
        raise HTTPException(422, "Invalid guest input")
    if value["rsvp_status"] not in ("pending", "attending", "declined"):
        raise HTTPException(
            400, "rsvp_status must be one of: pending, attending, declined"
        )
    number = store.create({key: value[key] for key in REQUIRED})
    logger.info("registered guest %d", number)
    return {"guest_id": number}


@app.get("/admin/guests")
def roster():
    return {
        "guests": [
            full_record(number, row) for number, row in store.rows.items()
        ]
    }


@app.get("/admin/guests/{guest_id}")
def roster_entry(guest_id: int):
    return full_record(guest_id, store.find(guest_id))


@app.get("/profiles/{guest_id}")
def show_profile(guest_id: int, x_user_id: str | None = Header(default=None)):
    guest = for_user(guest_id, x_user_id)
    integrations.track("profile_view", properties={"guest_id": guest_id})
    logger.info("opened profile %d", guest_id)
    visible = ("guest_name", "dietary_needs", "address", "rsvp_status")
    return {"guest_id": guest_id, **{key: guest[key] for key in visible}}


@app.post("/profiles/{guest_id}/reminder")
async def send_reminder(
    guest_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    guest = for_user(guest_id, x_user_id)
    await read_object(request)
    if guest["rsvp_status"] != "pending":
        raise HTTPException(400, "RSVP is not pending")
    integrations.send_sms(
        phone=guest["reminder_phone"], text="Wedding RSVP reminder"
    )
    logger.info("sent reminder for guest %d", guest_id)
    return {"sent": True}


@app.delete("/profiles/{guest_id}", status_code=204)
def remove_profile(guest_id: int, x_user_id: str | None = Header(default=None)):
    for_user(guest_id, x_user_id)
    store.rows.pop(guest_id)
    logger.info("removed guest %d", guest_id)
    return Response(status_code=204)
