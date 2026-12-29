from contextlib import asynccontextmanager
import os
from urllib.parse import urlsplit

from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api import auth, commerce, eval as eval_api, genie
from app.config import Settings, get_settings
from app.database import get_engine
from app.llm.factory import close_providers
from app.mcp_server.server import build_mcp_app
from app.services.errors import CommerceError


def configuration_diagnostics(settings: Settings) -> dict[str, bool]:
    """Expose configuration presence only; never return environment values."""
    provider_name = settings.llm_provider.strip().lower()
    key_present = bool(settings.gemini_api_key and settings.gemini_api_key.get_secret_value())
    model_present = bool(settings.gemini_model.strip())

    parsed = urlsplit(settings.mcp_base_url.strip())
    local_demo_endpoint = (
        parsed.scheme == "http"
        and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        and parsed.path.rstrip("/") == "/mcp"
        and not parsed.query
        and not parsed.fragment
        and not parsed.username
        and not parsed.password
    )
    provider_configured = (
        (provider_name == "gemini" and key_present and model_present)
        or (provider_name == "demo" and settings.demo_mode_enabled and local_demo_endpoint
            and not os.environ.get("RENDER_EXTERNAL_URL", "").strip())
    )
    return {
        "genie_enabled": bool(settings.genie_enabled),
        "llm_provider_set": bool(provider_name),
        "llm_provider_supported": provider_name in {"gemini", "demo"},
        "gemini_provider_selected": provider_name == "gemini",
        "gemini_api_key_present": key_present,
        "gemini_model_present": model_present,
        "demo_mode_enabled": bool(settings.demo_mode_enabled),
        "provider_configured": bool(provider_configured),
        "genie_ready": bool(settings.genie_enabled and provider_configured),
    }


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

    @app.get("/api/configz")
    def configz(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return configuration_diagnostics(get_settings())

    app.mount("/", mcp_app)  # last, so it serves exactly /mcp without a redirect
    return app
