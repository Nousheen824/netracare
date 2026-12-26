"""App entry: CORS, error handler, startup (tables + CSV load).
Run:  uvicorn app.main:app --reload     (add NETRA_SEED=1 to load demo appointments)"""
import logging
import os
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import llm, loader, rag
from .auth import RefusalError
from .db import get_engine
from .routes import router


def _warm_index() -> None:
    """Open the saved index (loads the embedding model) so the first chat is not slow. Never builds it."""
    try:
        rag.get_index()
    except Exception as e:
        logging.getLogger('netracare.rag').error(
            'Knowledge base not available (%s). Chat will say it cannot answer. Run: python scripts/build_index.py',
            type(e).__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    engine = get_engine()
    loader.init_db(engine)
    loader.load_pack2(engine)
    if os.environ.get("NETRA_SEED") == "1":  # same as `python -m app.loader --with-seed`
        loader.load_seed_appointments(engine)
    llm.ensure_pool()  # start making facts now, so the first login is instant
    threading.Thread(target=_warm_index, daemon=True, name='rag-warmup').start()
    yield


app = FastAPI(title="NetraCare API", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(RefusalError)
async def refusal_handler(_: Request, exc: RefusalError):
    content = {"code": exc.r.code, "message": exc.r.message}
    if exc.emergency:
        content = {"emergency": exc.emergency, **content}
    return JSONResponse(status_code=exc.r.http_status, content=content)


@app.exception_handler(RequestValidationError)
async def validation_handler(_: Request, exc: RequestValidationError):
    first = exc.errors()[0]
    where = ".".join(str(x) for x in first["loc"] if x != "body")
    if where == "reason":
        return JSONResponse(status_code=422, content={
            "code": "REASON_REQUIRED", "message": "Please give the reason for your visit (1 to 300 characters)."})
    return JSONResponse(status_code=422, content={"code": "INVALID_INPUT", "message": f"Invalid {where}: {first['msg']}"})


app.include_router(router)

