import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")


class Queue:
    def __init__(self):
        self.items = {}
        self.views = {}
        self.counter = 0

    def add(self, values):
        self.counter += 1
        number = self.counter
        self.items[number] = dict(
            id=number,
            username=values["username"],
            ip=values["ip"],
            message_text=values["message_text"],
            queue_tag=values.get("queue_tag", "general"),
            status="pending",
        )
        return number

    def view(self, number):
        if number not in self.items:
            return None
        if number not in self.views:
            self.views[number] = dict(self.items[number])
        return dict(self.views[number])

    def decide(self, number, decision):
        self.items[number]["status"] = decision
        self.views.pop(number, None)


queue = Queue()


def fail(code, reason):
    return JSONResponse({"error": reason}, status_code=code)


async def parse(request):
    try:
        value = await request.json()
        return value if type(value) is dict else None
    except (ValueError, UnicodeDecodeError):
        return None


def strings(value, names):
    return value is not None and all(
        type(value.get(name)) is str for name in names
    )


@app.post("/messages")
async def submit(request: Request):
    if not request.headers.get("X-User-Id"):
        return fail(401, "missing user")
    data = await parse(request)
    if not strings(data, ("username", "ip", "message_text")):
        return fail(422, "invalid input")
    if type(data.get("queue_tag", "general")) is not str:
        return fail(422, "invalid input")
    number = queue.add(data)
    logger.info("queued message %d", number)
    return JSONResponse(
        {"id": number, "status": "pending"}, status_code=201
    )


@app.get("/admin/queue/{id}")
async def detail(id: int):
    view = queue.view(id)
    if view is None:
        return fail(404, "not found")
    logger.info("opened queue item %d", id)
    return view


@app.post("/admin/queue/{id}/review")
async def decide(id: int, request: Request):
    if id not in queue.items:
        return fail(404, "not found")
    data = await parse(request)
    if not strings(data, ("decision",)):
        return fail(422, "invalid input")
    choice = data["decision"]
    if choice not in {"approved", "rejected"}:
        return fail(422, "invalid decision")
    if queue.items[id]["status"] != "pending":
        return fail(409, "already reviewed")
    queue.decide(id, choice)
    logger.info("reviewed queue item %d", id)
    return {"id": id, "status": choice}
