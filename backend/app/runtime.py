import logging
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI

from app.agent.prompts import NARRATOR_PROMPT
from app.core.models import Attributes, DEFAULT_ALLOCATION, calculate_derived_vitals
from app.core.world_loader import list_world_templates
from app.database.store import GameStore
from app.services.game_services import GameService

logger = logging.getLogger(__name__)

# 加载 backend/.env
BACKEND_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BACKEND_DIR / ".env")

_raw_db_path = os.getenv("GAME_DB_PATH", "data/game.db").strip() or "data/game.db"
_resolved_db = Path(_raw_db_path)
DB_PATH = _resolved_db if _resolved_db.is_absolute() else (BACKEND_DIR / _resolved_db)
store = GameStore(f"sqlite:///{DB_PATH.as_posix()}")


def get_active_model_info() -> dict[str, str]:
    active = store.get_active_llm_config()
    if active is not None and active.get("api_key", "").strip():
        return {
            "name": str(active.get("name", "")),
            "model": str(active.get("model", "")),
            "base_url": str(active.get("base_url", "")),
        }
    return {
        "name": "env",
        "model": os.getenv("LLM_MODEL", "gpt-4o-mini"),
        "base_url": os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"),
    }


def get_llm() -> ChatOpenAI:
    """动态读取当前激活的 LLM 配置（带显式超时与重试，前端热切换后立即生效）"""
    timeout = float(os.getenv("LLM_TIMEOUT", "30"))
    max_retries = int(os.getenv("LLM_MAX_RETRIES", "2"))

    active = store.get_active_llm_config()
    if active is not None and active.get("api_key", "").strip():
        return ChatOpenAI(
            api_key=active["api_key"],
            base_url=active["base_url"],
            model=active["model"],
            temperature=float(active.get("temperature", 0.7)),
            timeout=timeout,
            max_retries=max_retries,
        )

    api_key = os.getenv("LLM_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("未检测到可用 LLM 配置，请在主界面的「LLM 模型配置」中添加并激活一个模型")
    return ChatOpenAI(
        api_key=api_key,
        base_url=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"),
        model=os.getenv("LLM_MODEL", "gpt-4o-mini"),
        temperature=0.7,
        timeout=timeout,
        max_retries=max_retries,
    )


def get_active_narrator_prompt() -> str:
    """返回当前生效的 DM 叙事系统提示词（数据库有自定义则优先使用，否则回退内置默认）"""
    custom = store.get_setting("narrator_prompt")
    if custom and custom.strip():
        return custom.strip()
    return NARRATOR_PROMPT


service = GameService(store, llm_provider=get_llm)


def build_character_profile_dict(
    profile_id: str,
    *,
    name: str,
    bio: str,
    allocation: dict[str, int],
    existing_starter_skill: dict[str, Any] | None = None,
    target_service: GameService | None = None,
) -> dict[str, Any]:
    """根据玩家分配点数构建人物卡字典，并在缺失时自动生成初始招牌技能"""
    svc = target_service or service
    attrs = Attributes.from_player_allocation(**allocation)
    max_hp, max_mp = calculate_derived_vitals(attrs)
    attr_dict = attrs.model_dump()
    top_attr = max(attr_dict, key=lambda k: attr_dict[k])
    starter_skill = existing_starter_skill
    if starter_skill is None:
        skill_obj = svc.generate_skill_safe(
            context=f"角色「{name.strip()}」的初始招牌技能。人物简介：{bio.strip() or '无'}",
            preferred_attr=top_attr,
        )
        starter_skill = skill_obj.model_dump(mode="json")
    return {
        "profile_id": profile_id,
        "name": name.strip(),
        "bio": bio.strip(),
        "allocation": {k: int(allocation.get(k, 0)) for k in Attributes.model_fields},
        "attributes": attr_dict,
        "max_hp": max_hp,
        "max_mp": max_mp,
        "starter_skill": starter_skill,
    }


def ensure_initialized(
    target_store: GameStore | None = None,
    target_service: GameService | None = None,
) -> None:
    """应用启动时安全初始化默认存档与种子数据：不在异常时静默清空现有存档"""
    st = target_store or store
    svc = target_service or service
    world = st.get_world()
    if world is None:
        available = list_world_templates()
        if available:
            preferred = next(
                (w["world_id"] for w in available if w["world_id"] == "dark_forest"),
                available[0]["world_id"],
            )
            logger.info("未检测到现有存档，初始化世界剧本: %s", preferred)
            svc.init_world(world_id=preferred)
        else:
            logger.info("世界库为空，跳过自动开局，等待玩家在主界面新建或导入世界")

    if not st.list_character_profiles():
        st.save_character_profile(
            build_character_profile_dict(
                "char_default_allen",
                name="艾伦",
                bio="曾在灰雾边陲服役的流浪剑士，擅长正面交锋与野外求生。",
                allocation=DEFAULT_ALLOCATION,
                target_service=svc,
            )
        )

    if not st.list_llm_configs():
        env_key = os.getenv("LLM_API_KEY", "").strip()
        if env_key:
            st.save_llm_config(
                {
                    "config_id": "llm_env_default",
                    "name": "默认配置 (.env)",
                    "base_url": os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"),
                    "model": os.getenv("LLM_MODEL", "gpt-4o-mini"),
                    "api_key": env_key,
                    "temperature": float(os.getenv("LLM_TEMPERATURE", "0.7")),
                    "is_active": True,
                }
            )
