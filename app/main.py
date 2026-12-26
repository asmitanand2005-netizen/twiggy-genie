"""One FastAPI app: the REST API and the MCP server."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy import text

from app.api import eval as eval_api
from app.config import settings
from app.db import engine, transaction
from app.errors import Refusal
from app.mcp_server import mcp

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

mcp_app = mcp.streamable_http_app(
    stateless_http=True,  # no session memory, so a restart never breaks a client
    json_response=True,
    transport_security=TransportSecuritySettings(
        allowed_hosts=settings.hosts, allowed_origins=settings.origins
    ),
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # A mounted app's own startup is not run for it, so run it here.
    async with mcp_app.router.lifespan_context(mcp_app):
        yield
    await engine.dispose()


app = FastAPI(title="Twiggy", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.origins,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Mcp-Session-Id"],
)


@app.exception_handler(Refusal)
async def on_refusal(_: Request, error: Refusal) -> JSONResponse:
    return JSONResponse(
        {"ok": False, "code": error.code, "message": error.message}, status_code=400
    )


@app.api_route("/ping", methods=["GET", "HEAD"])  # uptime monitors often send HEAD
async def ping() -> dict[str, str]:
    """Is the app up? Skips the database, because this is called around the clock."""
    return {"status": "ok"}


@app.get("/health")
async def health() -> dict[str, str]:
    """Are the app and its database both up?"""
    async with transaction() as db:
        await db.execute(text("select 1"))
    return {"status": "ok"}


app.include_router(eval_api.router)
app.mount("/", mcp_app)  # serves /mcp. Last, because it catches every other path
