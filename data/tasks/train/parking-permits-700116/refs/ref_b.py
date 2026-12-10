import logging
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")


class PermitInput(BaseModel):
    name: str
    plate_number: str
    street_address: str


class PermitPatch(BaseModel):
    name: str | None = None
    plate_number: str | None = None
    street_address: str | None = None


class Store:
    def __init__(self):
        self.by_id = {}

    def create(self, resident, values):
        identifier = uuid4().hex
        self.by_id[identifier] = {"resident": resident, "values": values}
        return identifier

    def find(self, identifier, resident=None):
        item = self.by_id.get(identifier)
        if item is None or (resident is not None and item["resident"] != resident):
            raise HTTPException(404, "Permit not found")
        return item

    def full(self, identifier, item):
        return {"permit_id": identifier, **item["values"]}


store = Store()


def caller(x_user_id: str = Header(alias="X-User-Id")):
    return x_user_id


@app.post("/permits", status_code=201)
def create_permit(payload: PermitInput, resident: str = Depends(caller)):
    identifier = store.create(resident, payload.model_dump())
    logger.info("created permit %s", identifier)
    return store.full(identifier, store.find(identifier, resident))


@app.get("/permits")
def resident_list(resident: str = Depends(caller)):
    logger.info("listed resident permits")
    return {
        "permits": [
            {"permit_id": identifier, "plate_number": item["values"]["plate_number"]}
            for identifier, item in store.by_id.items()
            if item["resident"] == resident
        ]
    }


@app.get("/permits/{permit_id}")
def resident_detail(permit_id: str, resident: str = Depends(caller)):
    item = store.find(permit_id, resident)
    logger.info("viewed permit %s", permit_id)
    return store.full(permit_id, item)


@app.patch("/permits/{permit_id}")
def change_permit(permit_id: str, payload: PermitPatch, resident: str = Depends(caller)):
    item = store.find(permit_id, resident)
    item["values"].update(payload.model_dump(exclude_unset=True))
    logger.info("changed permit %s", permit_id)
    return store.full(permit_id, item)


@app.delete("/permits/{permit_id}")
def delete_permit(permit_id: str, resident: str = Depends(caller)):
    store.find(permit_id, resident)
    del store.by_id[permit_id]
    logger.info("deleted permit %s", permit_id)
    return {"deleted": True}


@app.get("/admin/permits")
def inventory():
    logger.info("listed staff inventory")
    return {
        "permits": [
            store.full(identifier, item) for identifier, item in store.by_id.items()
        ]
    }


@app.get("/admin/permits/{permit_id}")
def inventory_detail(permit_id: str):
    item = store.find(permit_id)
    logger.info("staff viewed permit %s", permit_id)
    return store.full(permit_id, item)
