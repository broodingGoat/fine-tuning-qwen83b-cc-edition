import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
audit = logging.getLogger("app")
badges = {}
next_badge_id = 1

new_fields = {
    "name", "company", "dietary_needs", "pickup_email", "pickup_phone",
    "ticket_number", "print_note", "print_format",
}
edit_fields = {"company", "dietary_needs", "print_note"}


def failure(code, reason):
    return JSONResponse({"error": reason}, status_code=code)


async def parse(request, required):
    try:
        value = await request.json()
    except Exception:
        return None
    if not isinstance(value, dict):
        return None
    for key in required:
        if key not in value or not isinstance(value[key], str):
            return None
    return value


def attendee(request):
    return request.headers.get("x-user-id")


def lookup(request, number):
    badge = badges.get(number)
    return badge if badge is not None and badge["attendee"] == attendee(request) else None


@app.post("/badges")
async def submit(request: Request):
    global next_badge_id
    who = attendee(request)
    if not who:
        return failure(422, "Missing X-User-Id")
    data = await parse(request, new_fields)
    if data is None:
        return failure(422, "Invalid input")
    if data["print_format"] not in {"standard", "large"}:
        return failure(400, "print_format must be one of: standard, large")
    number = next_badge_id
    next_badge_id += 1
    badges[number] = dict(
        id=number, attendee=who, status="draft",
        **{key: data[key] for key in new_fields},
    )
    audit.info("badge_created id=%d", number)
    return JSONResponse({"id": number}, status_code=201)


@app.get("/badges/{number}")
async def preview(number: int, request: Request):
    if not attendee(request):
        return failure(422, "Missing X-User-Id")
    badge = lookup(request, number)
    if badge is None:
        return failure(404, "Badge not found")
    return {
        "id": number,
        "name": badge["name"],
        "company": badge["company"],
        "dietary_needs": badge["dietary_needs"],
        "print_format": badge["print_format"],
        "status": badge["status"],
    }


@app.patch("/badges/{number}")
async def revise(number: int, request: Request):
    if not attendee(request):
        return failure(422, "Missing X-User-Id")
    badge = lookup(request, number)
    if badge is None:
        return failure(404, "Badge not found")
    changes = await parse(request, edit_fields)
    if changes is None:
        return failure(422, "Invalid input")
    if badge["status"] != "draft":
        return failure(409, "Badge already printed")
    for field in edit_fields:
        badge[field] = changes[field]
    audit.info("badge_updated id=%d", number)
    return {"id": number, "status": "draft"}


@app.post("/badges/{number}/print")
async def send_to_printer(number: int, request: Request):
    if not attendee(request):
        return failure(422, "Missing X-User-Id")
    badge = lookup(request, number)
    if badge is None:
        return failure(404, "Badge not found")
    job = await parse(request, {"printer_name"})
    if job is None:
        return failure(422, "Invalid input")
    if badge["status"] != "draft":
        return failure(409, "Badge already printed")
    badge["status"] = "printed"
    audit.info("badge_printed id=%d", number)
    return {"id": number, "status": "printed", "printer_name": job["printer_name"]}
