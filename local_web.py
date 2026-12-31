"""Serve the existing booking UI and APIs from one local WSL process."""

from contextlib import asynccontextmanager
import os
from pathlib import Path
import sys

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Request
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import PlainTextResponse
from starlette.staticfiles import StaticFiles
import uvicorn

from generate_keys import create_env_file, generate_fernet_key, generate_jwt_secret


ROOT = Path(__file__).resolve().parent
PORT = 3000
LOCAL_ORIGINS = {f"http://{host}:{PORT}" for host in ("127.0.0.1", "localhost")}


class Frontend(StaticFiles):
    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code != 404 or Path(path).suffix:
                raise
            return await super().get_response("index.html", scope)


def create_app():
    dist = ROOT / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        raise RuntimeError("The frontend has not been built.")

    state = Path(os.getenv("THSR_WEB_STATE_DIR") or ROOT / ".local-web").resolve()
    state.mkdir(parents=True, exist_ok=True)
    keys = state / "keys.env"
    if not keys.exists():
        create_env_file(generate_jwt_secret(), generate_fernet_key(), filename=keys)
    load_dotenv(keys, override=True)
    os.environ["THSR_DATABASE_URL"] = f"sqlite:///{state / 'accounts.sqlite3'}"

    sys.path.insert(0, str(ROOT / "auth_service"))
    import auth_api
    from thsr_py import api

    async def signed_in_user(user=Depends(auth_api.get_current_user)):
        return user.id

    api.app.dependency_overrides[api.get_current_user] = signed_in_user

    @asynccontextmanager
    async def lifespan(app):
        async with api.app.router.lifespan_context(api.app):
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def restrict_to_windows_loopback(request: Request, call_next):
        if request.client.host not in ("127.0.0.1", "::1"):
            return PlainTextResponse("Local access only", status_code=403)
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            same_origin = request.headers.get("sec-fetch-site") == "same-origin"
            if origin and origin not in LOCAL_ORIGINS and not same_origin:
                return PlainTextResponse("Invalid origin", status_code=403)
        return await call_next(request)

    app.mount("/api", api.app)
    app.mount("/auth", auth_api.app)
    app.mount("/", Frontend(directory=dist, html=True))
    return app


if __name__ == "__main__":
    uvicorn.run(create_app(), host="127.0.0.1", port=PORT, proxy_headers=False)
