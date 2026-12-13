import itertools, logging
from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import integrations
app = FastAPI()
log = logging.getLogger("app")
_ids = itertools.count(1)

_a = {}
class A(BaseModel):
    name: str
    email: str
@app.post("/accounts", status_code=201)
def create(a: A, x_user_id: str = Header(...)):
    i = next(_ids); _a[i] = {"id": i, "owner": x_user_id, "name": a.name, "email": a.email, "deleted": False}
    return {"id": i}
@app.get("/admin/accounts")
def accounts():
    return [{k: v[k] for k in ("id", "name", "email", "deleted")} for v in _a.values()]
@app.get("/admin/stats")
def stats():
    return {"accounts": sum(not v["deleted"] for v in _a.values()), "deleted": sum(v["deleted"] for v in _a.values())}
@app.delete("/accounts/me", status_code=204)
def delete(x_user_id: str = Header(...)):
    for v in _a.values():
        if v["owner"] == x_user_id and not v["deleted"]:
            v["deleted"] = True
            return Response(status_code=204)
    raise HTTPException(404)
