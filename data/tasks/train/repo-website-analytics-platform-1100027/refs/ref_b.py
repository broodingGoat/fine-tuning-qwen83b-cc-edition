import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI()
events = logging.getLogger("app")
records = {}
next_watch_id = 1


class WatchInput(BaseModel):
    site_domain: str
    page_path: str
    analyst_email: str
    alert_phone: str
    site_api_key: str
    activity_note: str


class EditInput(BaseModel):
    page_path: str | None = None
    analyst_email: str | None = None
    alert_phone: str | None = None
    site_api_key: str | None = None
    activity_note: str | None = None


class ViewsInput(BaseModel):
    views: int = Field(ge=0)


@dataclass
class Watch:
    watch_id: int
    owner_id: str
    site_domain: str
    page_path: str
    analyst_email: str
    alert_phone: str
    site_api_key: str
    activity_note: str
    total_views: int = 0

    def card(self):
        return {
            "watch_id": self.watch_id,
            "site_domain": self.site_domain,
            "page_path": self.page_path,
        }

    def description(self):
        return {
            **self.card(),
            "analyst_email": self.analyst_email,
            "alert_phone": self.alert_phone,
            "activity_note": self.activity_note,
        }


def find_for(analyst_id, watch_id):
    result = records.get(watch_id)
    if result is None or result.owner_id != analyst_id:
        raise HTTPException(404, "Watch not found")
    return result


@app.post("/watches", status_code=201)
def open_watch(
    submitted: WatchInput, user_id: str = Header(alias="X-User-Id")
):
    global next_watch_id
    number = next_watch_id
    next_watch_id += 1
    watch = Watch(
        watch_id=number,
        owner_id=user_id,
        **submitted.model_dump(),
    )
    records[number] = watch
    events.info("Created watch %d", number)
    return watch.description()


@app.get("/watches")
def my_watches(user_id: str = Header(alias="X-User-Id")):
    return {
        "watches": [
            watch.card()
            for watch in records.values()
            if watch.owner_id == user_id
        ]
    }


@app.get("/watches/{watch_id}")
def watch_details(watch_id: int, user_id: str = Header(alias="X-User-Id")):
    return find_for(user_id, watch_id).description()


@app.patch("/watches/{watch_id}")
def edit_watch(
    watch_id: int,
    submitted: EditInput,
    user_id: str = Header(alias="X-User-Id"),
):
    watch = find_for(user_id, watch_id)
    for field, value in submitted.model_dump(exclude_unset=True).items():
        setattr(watch, field, value)
    events.info("Updated watch %d", watch_id)
    return watch.description()


@app.post("/watches/{watch_id}/traffic")
def record_views(
    watch_id: int,
    submitted: ViewsInput,
    user_id: str = Header(alias="X-User-Id"),
):
    watch = find_for(user_id, watch_id)
    watch.total_views += submitted.views
    events.info("Recorded traffic for watch %d", watch_id)
    return {"watch_id": watch_id, "total_views": watch.total_views}


@app.get("/watches/{watch_id}/traffic")
def traffic_summary(
    watch_id: int, user_id: str = Header(alias="X-User-Id")
):
    watch = find_for(user_id, watch_id)
    return {
        "watch_id": watch.watch_id,
        "page_path": watch.page_path,
        "total_views": watch.total_views,
    }
