from contextlib import asynccontextmanager
import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agent.simple_graph import ensure_initialized
from app.api.chat import router as chat_router
from app.api.game import router as game_router
from app.api.llm import router as llm_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_initialized()
    yield


app = FastAPI(title="AI-TRPG Sandbox API", lifespan=lifespan)

_DEFAULT_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]
_raw_origins = os.getenv("CORS_ORIGINS", "").strip()
cors_origins = (
    [o.strip() for o in _raw_origins.split(",") if o.strip()]
    if _raw_origins
    else _DEFAULT_CORS_ORIGINS
)
allow_credentials = "*" not in cors_origins

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=allow_credentials,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)


@app.middleware("http")
async def optional_api_token_guard(request: Request, call_next):
    """当环境变量配置了 API_AUTH_TOKEN 时启用 Bearer 鉴权（本地未配置时保持直连开发体验）"""
    expected_token = os.getenv("API_AUTH_TOKEN", "").strip()
    if (
        expected_token
        and request.method != "OPTIONS"
        and request.url.path not in ("/health", "/docs", "/openapi.json", "/redoc")
    ):
        auth_header = request.headers.get("Authorization", "")
        if auth_header != f"Bearer {expected_token}":
            return JSONResponse(status_code=401, content={"detail": "未授权访问：缺少或无效的 API Token"})
    return await call_next(request)


app.include_router(game_router)
app.include_router(chat_router)
app.include_router(llm_router)


@app.get("/health")
def health():
    return {"status": "ok"}
