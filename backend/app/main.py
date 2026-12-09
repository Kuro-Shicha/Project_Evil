from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.chat import router as chat_router
from app.api.game import router as game_router
from app.api.llm import router as llm_router


app = FastAPI(title="AI-TRPG Sandbox API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(game_router)
app.include_router(chat_router)
app.include_router(llm_router)


@app.get("/health")
def health():
    return {"status": "ok"}
