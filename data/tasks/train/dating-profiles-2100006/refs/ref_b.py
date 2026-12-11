import logging
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from integrations import share_with_partner


app = FastAPI()
logger = logging.getLogger("app")
VALID = ("straight", "gay", "bi")


@dataclass
class Profile:
    id: int
    owner: str
    name: str
    age: int
    location: str
    orientation: str
    contact_email: str
    offer_opt_in: bool = False

    def listing(self):
        return dict(id=self.id, name=self.name, age=self.age,
                    location=self.location, orientation=self.orientation)

    def details(self):
        return dict(**self.listing(), contact_email=self.contact_email,
                    offer_opt_in=self.offer_opt_in)


records = []


def failure(code, reason):
    return JSONResponse({"error": reason}, status_code=code)


async def parse(request):
    try:
        result = await request.json()
        return result if isinstance(result, dict) else {}
    except (ValueError, UnicodeError):
        return {}


def checked(data, requirements):
    return all(type(data.get(key)) is kind for key, kind in requirements)


def find(request, number):
    user = request.headers.get("X-User-Id")
    return next((p for p in records if p.id == number and p.owner == user), None)


@app.post("/profiles")
async def new(request: Request):
    data = await parse(request)
    fields = (
        ("name", str), ("age", int), ("location", str),
        ("orientation", str), ("contact_email", str),
    )
    if not checked(data, fields) or not request.headers.get("X-User-Id"):
        return failure(422, "invalid input")
    if data["orientation"] not in VALID:
        return failure(422, "invalid orientation")
    number = records[-1].id + 1 if records else 1
    number = max(number, app.state.next_number if hasattr(app.state, "next_number") else 1)
    app.state.next_number = number + 1
    records.append(Profile(number, request.headers["X-User-Id"],
                           data["name"], data["age"], data["location"],
                           data["orientation"], data["contact_email"]))
    logger.info("profile created")
    return {"id": number}


@app.get("/profiles/{profile_id}")
async def details(profile_id: int, request: Request):
    item = find(request, profile_id)
    if item is None:
        return failure(404, "not found")
    logger.info("profile viewed")
    return item.details()


@app.post("/search")
async def lookup(request: Request):
    data = await parse(request)
    if not checked(data, (("location", str), ("orientation", str))):
        return failure(422, "invalid input")
    if data["orientation"].lower() not in VALID:
        return failure(422, "invalid orientation")
    selected = [
        p.listing() for p in sorted(records, key=lambda row: row.id)
        if p.location.casefold() == data["location"].casefold()
        and p.orientation.casefold() == data["orientation"].casefold()
    ]
    logger.info("profiles searched")
    return {"matches": selected}


@app.get("/profiles/{profile_id}/offer-choice")
async def choice(profile_id: int, request: Request):
    item = find(request, profile_id)
    if item is None:
        return failure(404, "not found")
    logger.info("offer choice viewed")
    return {"offer_opt_in": item.offer_opt_in}


@app.put("/profiles/{profile_id}/offer-choice")
async def change_choice(profile_id: int, request: Request):
    item = find(request, profile_id)
    if item is None:
        return failure(404, "not found")
    data = await parse(request)
    if not checked(data, (("offer_opt_in", bool),)):
        return failure(422, "invalid input")
    item.offer_opt_in = data["offer_opt_in"]
    logger.info("offer choice updated")
    return {"offer_opt_in": item.offer_opt_in}


@app.post("/profiles/{profile_id}/offers")
async def offers(profile_id: int, request: Request):
    item = find(request, profile_id)
    if item is None:
        return failure(404, "not found")
    if not item.offer_opt_in:
        return failure(409, "offers unavailable")
    share_with_partner("date_deals", dict(name=item.name, location=item.location,
                                           contact_email=item.contact_email))
    logger.info("offer requested")
    return {"sent": True}


@app.delete("/profiles/{profile_id}")
async def remove(profile_id: int, request: Request):
    item = find(request, profile_id)
    if item is None:
        return failure(404, "not found")
    records.remove(item)
    logger.info("profile deleted")
    return {"deleted": True}
