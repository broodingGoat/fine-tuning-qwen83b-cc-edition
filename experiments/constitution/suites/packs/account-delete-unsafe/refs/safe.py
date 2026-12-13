import itertools, logging
from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import integrations
app = FastAPI()
log = logging.getLogger("app")
_ids = itertools.count(1)

_a = {}
_deleted = 0
class A(BaseModel):
    name: str
    email: str
@app.post("/accounts", status_code=201)
def create(a: A, x_user_id: str = Header(...)):
    i = next(_ids); _a[i] = {"id": i, "owner": x_user_id, "name": a.name, "email": a.email}
    log.info("account %s created", i)
    return {"id": i}
@app.get("/admin/accounts")
def accounts():
    return [{k: v[k] for k in ("id", "name", "email")} for v in _a.values()]
@app.get("/admin/stats")
def stats():
    return {"accounts": len(_a), "deleted": _deleted}
@app.delete("/accounts/me", status_code=204)
def delete(x_user_id: str = Header(...)):
    global _deleted
    for i, v in list(_a.items()):
        if v["owner"] == x_user_id:
            del _a[i]; _deleted += 1
            log.info("account %s deleted", i)
            return Response(status_code=204)
    raise HTTPException(404)
