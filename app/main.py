"""One FastAPI app: the REST API, Genie, the MCP server and the website."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy import text

from app.api import auth, chat, shop
from app.api import eval as eval_api
from app.config import settings
from app.db import engine, transaction
from app.errors import Refusal
from app.mcp_server import mcp
from app.schemas import RefusalResult

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx2").setLevel(logging.WARNING)  # one line per tool call is enough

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

STATUS_CODES = {  # refusals not listed here are a plain 400
    "wrong_login": 401,
    "order_not_found": 404,
    "conversation_not_found": 404,
    "confirmation_not_found": 404,
    "restaurant_not_found": 404,
    "dish_not_found": 404,
    "email_taken": 409,
    "too_many_attempts": 429,
}
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.origins,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Mcp-Session-Id"],
)


@app.exception_handler(Refusal)
async def on_refusal(_: Request, error: Refusal) -> JSONResponse:
    body = RefusalResult(code=error.code, message=error.message, alternatives=error.alternatives)
    status = STATUS_CODES.get(error.code, 400)
    return JSONResponse(body.model_dump(mode="json"), status_code=status)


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
app.include_router(auth.router)
app.include_router(shop.router)
app.include_router(chat.router)

# The website, if it has been built (npm run build in web/). It is one page plus its assets.
WEBSITE = Path(__file__).parent.parent / "web" / "dist"
if WEBSITE.is_dir():
    PAGE_HEADERS = {
        "Cache-Control": "no-cache",  # so a new deploy is picked up; the assets are cached
        "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; "
        "font-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    async def website() -> FileResponse:
        return FileResponse(WEBSITE / "index.html", headers=PAGE_HEADERS)

    @app.get("/favicon.svg", include_in_schema=False)
    async def favicon() -> FileResponse:
        return FileResponse(WEBSITE / "favicon.svg")

    app.mount("/assets", StaticFiles(directory=WEBSITE / "assets"))

app.mount("/", mcp_app)  # serves /mcp. Last, because it catches every other path
