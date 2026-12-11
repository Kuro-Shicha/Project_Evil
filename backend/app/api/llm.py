import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.agent.prompts import NARRATOR_PROMPT
from app.runtime import get_active_narrator_prompt, store


router = APIRouter(prefix="/api/llm", tags=["llm"])


class LLMConfigCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=40, description="配置显示名称")
    base_url: str = Field(..., min_length=1, description="OpenAI 兼容接口地址")
    model: str = Field(..., min_length=1, description="模型名称")
    api_key: str = Field(..., min_length=1, description="API Key")
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)# 越高越随机，越低越确定
    is_active: bool = Field(default=False)


class LLMConfigUpdate(BaseModel):
    name: str = Field(..., min_length=1, max_length=40)
    base_url: str = Field(..., min_length=1)
    model: str = Field(..., min_length=1)
    api_key: str | None = Field(default=None, description="留空则保留原 API Key")
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)


def _mask_key(key: str) -> str:
    k = key.strip()
    if len(k) <= 8:
        return "****" if k else ""
    return f"{k[:4]}****{k[-4:]}"


def _serialize_config(cfg: dict) -> dict:
    return {
        "config_id": cfg["config_id"],
        "name": cfg["name"],
        "base_url": cfg["base_url"],
        "model": cfg["model"],
        "api_key_masked": _mask_key(cfg.get("api_key", "")),
        "has_api_key": bool(cfg.get("api_key", "").strip()),
        "temperature": cfg.get("temperature", 0.7),
        "is_active": bool(cfg.get("is_active", False)),
    }


@router.get("/configs")
def list_llm_configs():
    configs = [_serialize_config(c) for c in store.list_llm_configs()]
    active = next((c for c in configs if c["is_active"]), None)
    return {"configs": configs, "active_config": active}


@router.post("/configs")
def create_llm_config(req: LLMConfigCreate):
    existing = store.list_llm_configs()
    should_activate = req.is_active or len(existing) == 0
    saved = store.save_llm_config(
        {
            "config_id": f"llm_{uuid.uuid4().hex[:8]}",
            "name": req.name.strip(),
            "base_url": req.base_url.strip(),
            "model": req.model.strip(),
            "api_key": req.api_key.strip(),
            "temperature": req.temperature,
            "is_active": should_activate,
        }
    )
    return {"config": _serialize_config(saved)}


@router.put("/configs/{config_id}")
def update_llm_config(config_id: str, req: LLMConfigUpdate):
    existing = store.get_llm_config(config_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="LLM 配置不存在")

    final_key = (
        req.api_key.strip()
        if req.api_key is not None and req.api_key.strip()
        else existing["api_key"]
    )
    saved = store.save_llm_config(
        {
            "config_id": config_id,
            "name": req.name.strip(),
            "base_url": req.base_url.strip(),
            "model": req.model.strip(),
            "api_key": final_key,
            "temperature": req.temperature,
            "is_active": existing["is_active"],
        }
    )
    return {"config": _serialize_config(saved)}


@router.post("/configs/{config_id}/activate")
def activate_llm_config(config_id: str):
    activated = store.activate_llm_config(config_id)
    if activated is None:
        raise HTTPException(status_code=404, detail="LLM 配置不存在")
    return {"status": "activated", "config": _serialize_config(activated)}


@router.delete("/configs/{config_id}")
def delete_llm_config(config_id: str):
    if not store.delete_llm_config(config_id):
        raise HTTPException(status_code=404, detail="LLM 配置不存在")
    return {"status": "deleted", "config_id": config_id}


# ==================== DM 叙事提示词（仅开放叙事层，不暴露规则路由） ====================


class NarratorPromptUpdate(BaseModel):
    prompt: str = Field(..., min_length=10, max_length=4000, description="自定义 DM 叙事提示词")


@router.get("/narrator-prompt")
def get_narrator_prompt():
    current = get_active_narrator_prompt()
    return {
        "prompt": current,
        "default_prompt": NARRATOR_PROMPT,
        "is_custom": store.get_setting("narrator_prompt") is not None,
    }


@router.put("/narrator-prompt")
def update_narrator_prompt(req: NarratorPromptUpdate):
    cleaned = req.prompt.strip()
    if len(cleaned) < 10:
        raise HTTPException(status_code=400, detail="叙事提示词不能少于 10 个字符")
    store.set_setting("narrator_prompt", cleaned)
    return {
        "status": "updated",
        "prompt": cleaned,
        "default_prompt": NARRATOR_PROMPT,
        "is_custom": True,
    }


@router.post("/narrator-prompt/reset")
def reset_narrator_prompt():
    store.delete_setting("narrator_prompt")
    return {
        "status": "reset",
        "prompt": NARRATOR_PROMPT,
        "default_prompt": NARRATOR_PROMPT,
        "is_custom": False,
    }
