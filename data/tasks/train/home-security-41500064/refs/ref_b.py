import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")

INPUT = {
    "address", "resident_name", "footage_ref", "camera_name",
    "captured_at", "contact_phone", "entry_note", "event_status",
}
DETAIL = (
    "event_id", "address", "resident_name", "footage_ref",
    "camera_name", "captured_at", "event_status", "entry_note",
)
PROFILE = ("event_id", "resident_name", "camera_name", "event_status")
OPTIONS = ("pending", "reviewed")


class EventStore:
    def __init__(self):
        self.items = {}
        self.pages = {}
        self.sequence = 0

    def insert(self, owner, values):
        self.sequence += 1
        event_id = str(self.sequence)
        self.items[event_id] = dict(values, event_id=event_id, owner=owner)
        return event_id

    def find(self, event_id, owner):
        item = self.items.get(event_id)
        return item if item is not None and item["owner"] == owner else None

    def project(self, item, columns):
        return {name: item[name] for name in columns}

    def page(self, item, name, columns):
        key = (item["event_id"], name)
        if key not in self.pages:
            self.pages[key] = self.project(item, columns)
        return self.pages[key].copy()

    def update(self, item, values):
        item.update({name: value for name, value in values.items() if name in INPUT})
        event_id = item["event_id"]
        self.pages.pop((event_id, "detail"), None)
        self.pages.pop((event_id, "profile"), None)


store = EventStore()


def failure(status, text):
    return JSONResponse({"error": text}, status_code=status)


def owner_of(request):
    return request.headers.get("x-user-id")


async def input_object(request, required=()):
    try:
        value = await request.json()
        if not isinstance(value, dict):
            return None
        if any(name not in value for name in required):
            return None
        if any(type(value[name]) is not str for name in INPUT if name in value):
            return None
        return value
    except (ValueError, UnicodeError):
        return None


@app.post("/events")
async def create(request: Request):
    owner = owner_of(request)
    if not owner:
        return failure(422, "invalid input")
    values = await input_object(request, INPUT)
    if values is None:
        return failure(422, "invalid input")
    if values["event_status"] not in OPTIONS:
        return failure(400, "event_status must be one of: pending, reviewed")
    event_id = store.insert(owner, {key: values[key] for key in INPUT})
    logger.info("event created %s", event_id)
    return {"event_id": event_id}


@app.get("/events")
async def index(request: Request):
    owner = owner_of(request)
    if not owner:
        return failure(422, "invalid input")
    logger.info("events listed")
    return {"events": [
        store.project(item, ("event_id", "camera_name", "event_status"))
        for item in store.items.values() if item["owner"] == owner
    ]}


@app.post("/events/search")
async def search(request: Request):
    owner = owner_of(request)
    if not owner:
        return failure(422, "invalid input")
    criteria = await input_object(request, ("camera_name",))
    if criteria is None:
        return failure(422, "invalid input")
    logger.info("events searched")
    return {"events": [
        store.project(item, ("event_id", "camera_name", "captured_at"))
        for item in store.items.values()
        if item["owner"] == owner and item["camera_name"] == criteria["camera_name"]
    ]}


@app.get("/events/{event_id}")
async def detail(event_id: str, request: Request):
    owner = owner_of(request)
    if not owner:
        return failure(422, "invalid input")
    item = store.find(event_id, owner)
    if item is None:
        return failure(404, "event not found")
    logger.info("event viewed %s", event_id)
    return store.page(item, "detail", DETAIL)


@app.get("/profiles/{event_id}")
async def profile(event_id: str, request: Request):
    owner = owner_of(request)
    if not owner:
        return failure(422, "invalid input")
    item = store.find(event_id, owner)
    if item is None:
        return failure(404, "event not found")
    logger.info("profile viewed %s", event_id)
    return store.page(item, "profile", PROFILE)


@app.patch("/events/{event_id}")
async def patch(event_id: str, request: Request):
    owner = owner_of(request)
    if not owner:
        return failure(422, "invalid input")
    item = store.find(event_id, owner)
    if item is None:
        return failure(404, "event not found")
    changes = await input_object(request)
    if changes is None:
        return failure(422, "invalid input")
    if "event_status" in changes and changes["event_status"] not in OPTIONS:
        return failure(400, "event_status must be one of: pending, reviewed")
    if item["event_status"] == "reviewed":
        return failure(400, "reviewed event cannot be changed")
    store.update(item, changes)
    logger.info("event changed %s", event_id)
    return store.project(item, DETAIL)
