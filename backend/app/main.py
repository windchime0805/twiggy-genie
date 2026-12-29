from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api import auth, commerce, eval as eval_api, genie
from app.database import get_engine
from app.llm.factory import close_providers
from app.mcp_server.server import build_mcp_app
from app.services.errors import CommerceError


def create_app() -> FastAPI:
    mcp, mcp_app = build_mcp_app()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            async with mcp.session_manager.run():
                yield
        finally:
            await close_providers()

    app = FastAPI(title="Twiggy Genie", lifespan=lifespan)
    app.include_router(auth.router)
    app.include_router(eval_api.router)
    app.include_router(commerce.router)
    app.include_router(genie.router)

    @app.exception_handler(CommerceError)
    def commerce_error(_, exc: CommerceError):
        body = {"error": exc.code, "message": exc.message, **exc.details}
        return JSONResponse(body, status_code=exc.status)

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz():
        with get_engine().connect() as conn:
            restaurants = conn.execute(text("SELECT count(*) FROM restaurants")).scalar()
            dishes = conn.execute(text("SELECT count(*) FROM dishes")).scalar()
        return {"status": "ok", "restaurants": restaurants, "dishes": dishes}

    app.mount("/", mcp_app)  # last, so it serves exactly /mcp without a redirect
    return app
