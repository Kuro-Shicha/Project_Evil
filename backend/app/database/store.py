from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import JSON, Integer, String, create_engine, event, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from app.core.models import Entity, MapNode


class ConcurrencyError(RuntimeError):
    """乐观锁版本冲突或并发写入冲突异常"""


class Base(DeclarativeBase):
    pass


# ==================== 表结构 (PO) ====================


class WorldStateRow(Base):
    __tablename__ = "world_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    version: Mapped[int] = mapped_column(Integer, default=0)
    action_count: Mapped[int] = mapped_column(Integer, default=0)
    current_node_id: Mapped[str] = mapped_column(String, default="")
    meta: Mapped[dict] = mapped_column(JSON, default=dict)


class EntityRow(Base):
    __tablename__ = "entities"

    entity_id: Mapped[str] = mapped_column(String, primary_key=True)
    is_player: Mapped[bool] = mapped_column(default=False)
    data: Mapped[dict] = mapped_column(JSON)


class MapNodeRow(Base):
    __tablename__ = "map_nodes"

    node_id: Mapped[str] = mapped_column(String, primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)


class GameEventRow(Base):
    __tablename__ = "game_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    event_type: Mapped[str] = mapped_column(String, default="")
    payload: Mapped[dict] = mapped_column(JSON)


class NarrativeLogRow(Base):
    """持久化剧情与对话历史（随单局 reset 清空，F5 刷新不丢剧情，并作为 DM 短期记忆源）"""

    __tablename__ = "narrative_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    role: Mapped[str] = mapped_column(String, default="dm")
    text: Mapped[str] = mapped_column(String, default="")
    rolls: Mapped[list] = mapped_column(JSON, default=list)
    state_changes: Mapped[list] = mapped_column(JSON, default=list)
    rule_error: Mapped[str | None] = mapped_column(String, nullable=True, default=None)
    timestamp: Mapped[str] = mapped_column(String, default="")


class AgentTraceRow(Base):
    """Agent 单回合完整运行追踪（规划输入/输出、校验重试、降级原因、RAG 召回、多步执行与耗时）"""

    __tablename__ = "agent_traces"

    trace_id: Mapped[str] = mapped_column(String, primary_key=True)
    created_at: Mapped[str] = mapped_column(String, default="")
    user_input: Mapped[str] = mapped_column(String, default="")
    status: Mapped[str] = mapped_column(String, default="ok")
    fallback_reason: Mapped[str | None] = mapped_column(String, nullable=True, default=None)
    total_ms: Mapped[int] = mapped_column(Integer, default=0)
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class CharacterProfileRow(Base):
    """玩家人物卡库（主界面 CRUD，独立于单局存档，重开不丢失）"""

    __tablename__ = "character_profiles"

    profile_id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String)
    data: Mapped[dict] = mapped_column(JSON)


class LLMConfigRow(Base):
    """多 LLM 配置库（支持前端 CRUD 与一键热切换）"""

    __tablename__ = "llm_configs"

    config_id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String)
    base_url: Mapped[str] = mapped_column(String)
    model: Mapped[str] = mapped_column(String)
    api_key: Mapped[str] = mapped_column(String, default="")
    temperature: Mapped[float] = mapped_column(default=0.7)
    is_active: Mapped[bool] = mapped_column(default=False)


class ItemCatalogRow(Base):
    """由 LLM 动态生成并按世界观持久化的道具库（不随单局 reset 删除）"""

    __tablename__ = "item_catalog"

    item_id: Mapped[str] = mapped_column(String, primary_key=True)
    world_id: Mapped[str] = mapped_column(String, index=True)
    rarity: Mapped[str] = mapped_column(String, default="common")
    data: Mapped[dict] = mapped_column(JSON)


class AppSettingRow(Base):
    """全局持久化设置（如自定义 DM 叙事提示词，不随单局 reset 删除）"""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(String, default="")


# ==================== Mapper / Repository ====================


class GameStore:
    def __init__(self, db_url: str = "sqlite:///data/game.db"):
        is_sqlite = db_url.startswith("sqlite:")
        is_memory = db_url == "sqlite:///:memory:"
        if db_url.startswith("sqlite:///") and not is_memory:
            db_file = Path(db_url.removeprefix("sqlite:///"))
            db_file.parent.mkdir(parents=True, exist_ok=True)
        connect_args = {"timeout": 15, "check_same_thread": False} if is_sqlite else {}
        self.engine = create_engine(db_url, connect_args=connect_args)
        if is_sqlite and not is_memory:
            @event.listens_for(self.engine, "connect")
            def _set_sqlite_pragma(dbapi_connection, _connection_record):
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA busy_timeout=15000")
                cursor.close()
        Base.metadata.create_all(self.engine)

    def reset(self) -> None:
        """清空当前对局表（保留人物卡库与 LLM 配置库）"""
        game_tables = [
            WorldStateRow.__table__,
            EntityRow.__table__,
            MapNodeRow.__table__,
            GameEventRow.__table__,
            NarrativeLogRow.__table__,
        ]
        Base.metadata.drop_all(self.engine, tables=game_tables)
        Base.metadata.create_all(self.engine)

    def commit_turn(
        self,
        *,
        version: int,
        action_count: int,
        current_node_id: str,
        expected_version: int | None = None,
        entities: list[Entity] | None = None,
        nodes: list[MapNode] | None = None,
        events: list[tuple[int, str, dict[str, Any]]] | None = None,
        meta: dict[str, Any] | None = None,
    ) -> None:
        """在同一 SQLite 事务中原子写入实体、节点、世界状态与事件日志，支持乐观锁版本校验"""
        with Session(self.engine) as session:
            try:
                existing = session.get(WorldStateRow, 1)
                final_meta = meta if meta is not None else (existing.meta if existing else {})

                if expected_version is not None:
                    res = session.execute(
                        update(WorldStateRow)
                        .where(
                            WorldStateRow.id == 1,
                            WorldStateRow.version == expected_version,
                        )
                        .values(
                            version=version,
                            action_count=action_count,
                            current_node_id=current_node_id,
                            meta=final_meta,
                        )
                    )
                    if res.rowcount != 1:
                        session.rollback()
                        raise ConcurrencyError(
                            f"世界状态版本冲突（期望 version={expected_version}），请刷新后重试"
                        )
                else:
                    session.merge(
                        WorldStateRow(
                            id=1,
                            version=version,
                            action_count=action_count,
                            current_node_id=current_node_id,
                            meta=final_meta,
                        )
                    )

                for ent in entities or []:
                    session.merge(
                        EntityRow(
                            entity_id=ent.entity_id,
                            is_player=ent.is_player,
                            data=ent.model_dump(mode="json"),
                        )
                    )
                for node in nodes or []:
                    session.merge(
                        MapNodeRow(
                            node_id=node.node_id,
                            data=node.model_dump(mode="json"),
                        )
                    )
                for ev_version, ev_type, ev_payload in events or []:
                    session.add(
                        GameEventRow(
                            version=ev_version,
                            event_type=ev_type,
                            payload=ev_payload,
                        )
                    )
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise ConcurrencyError("并发写入冲突，世界状态已变更，请重试") from exc

    # ---------- WorldState CRUD ----------

    def save_world(
        self,
        version: int,
        action_count: int,
        current_node_id: str,
        meta: dict[str, Any] | None = None,
    ) -> None:
        with Session(self.engine) as session:
            existing = session.get(WorldStateRow, 1)
            final_meta = meta if meta is not None else (existing.meta if existing else {})
            session.merge(
                WorldStateRow(
                    id=1,
                    version=version,
                    action_count=action_count,
                    current_node_id=current_node_id,
                    meta=final_meta,
                )
            )
            session.commit()

    def get_world(self) -> dict[str, Any] | None:
        with Session(self.engine) as session:
            row = session.get(WorldStateRow, 1)
            if row is None:
                return None
            return {
                "version": row.version,
                "action_count": row.action_count,
                "current_node_id": row.current_node_id,
                "meta": row.meta or {},
            }

    # ---------- Entity CRUD ----------

    def save_entity(self, entity: Entity) -> None:
        with Session(self.engine) as session:
            session.merge(
                EntityRow(
                    entity_id=entity.entity_id,
                    is_player=entity.is_player,
                    data=entity.model_dump(mode="json"),
                )
            )
            session.commit()

    def get_entity(self, entity_id: str) -> Entity | None:
        with Session(self.engine) as session:
            row = session.get(EntityRow, entity_id)
            return Entity.model_validate(row.data) if row else None

    def list_entities(self, is_player: bool | None = None) -> list[Entity]:
        with Session(self.engine) as session:
            stmt = select(EntityRow)
            if is_player is not None:
                stmt = stmt.where(EntityRow.is_player == is_player)
            rows = session.scalars(stmt).all()
            return [Entity.model_validate(r.data) for r in rows]

    def delete_entity(self, entity_id: str) -> bool:
        with Session(self.engine) as session:
            row = session.get(EntityRow, entity_id)
            if row is None:
                return False
            session.delete(row)
            session.commit()
            return True

    # ---------- MapNode CRUD ----------

    def save_node(self, node: MapNode) -> None:
        with Session(self.engine) as session:
            session.merge(
                MapNodeRow(
                    node_id=node.node_id,
                    data=node.model_dump(mode="json"),
                )
            )
            session.commit()

    def get_node(self, node_id: str) -> MapNode | None:
        with Session(self.engine) as session:
            row = session.get(MapNodeRow, node_id)
            return MapNode.model_validate(row.data) if row else None

    def list_nodes(self) -> list[MapNode]:
        with Session(self.engine) as session:
            rows = session.scalars(select(MapNodeRow)).all()
            return [MapNode.model_validate(r.data) for r in rows]

    # ---------- GameEvent CRUD ----------

    def append_event(self, version: int, event_type: str, payload: dict[str, Any]) -> None:
        with Session(self.engine) as session:
            session.add(
                GameEventRow(
                    version=version,
                    event_type=event_type,
                    payload=payload,
                )
            )
            session.commit()

    def list_events(self, limit: int = 50) -> list[dict[str, Any]]:
        with Session(self.engine) as session:
            stmt = select(GameEventRow).order_by(GameEventRow.version.asc()).limit(limit)
            rows = session.scalars(stmt).all()
            return [
                {
                    "id": r.id,
                    "version": r.version,
                    "event_type": r.event_type,
                    "payload": r.payload,
                }
                for r in rows
            ]

    # ---------- CharacterProfile CRUD ----------

    def save_character_profile(self, profile: dict[str, Any]) -> dict[str, Any]:
        with Session(self.engine) as session:
            session.merge(
                CharacterProfileRow(
                    profile_id=profile["profile_id"],
                    name=profile["name"],
                    data=profile,
                )
            )
            session.commit()
        return profile

    def get_character_profile(self, profile_id: str) -> dict[str, Any] | None:
        with Session(self.engine) as session:
            row = session.get(CharacterProfileRow, profile_id)
            return row.data if row else None

    def list_character_profiles(self) -> list[dict[str, Any]]:
        with Session(self.engine) as session:
            rows = session.scalars(select(CharacterProfileRow)).all()
            return [r.data for r in rows]

    def delete_character_profile(self, profile_id: str) -> bool:
        with Session(self.engine) as session:
            row = session.get(CharacterProfileRow, profile_id)
            if row is None:
                return False
            session.delete(row)
            session.commit()
            return True

    # ---------- LLMConfig CRUD ----------

    def save_llm_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        with Session(self.engine) as session:
            if cfg.get("is_active"):
                for other in session.scalars(select(LLMConfigRow)).all():
                    other.is_active = False
            session.merge(
                LLMConfigRow(
                    config_id=cfg["config_id"],
                    name=cfg["name"],
                    base_url=cfg["base_url"],
                    model=cfg["model"],
                    api_key=cfg.get("api_key", ""),
                    temperature=float(cfg.get("temperature", 0.7)),
                    is_active=bool(cfg.get("is_active", False)),
                )
            )
            session.commit()
        return self.get_llm_config(cfg["config_id"]) or cfg

    def get_llm_config(self, config_id: str) -> dict[str, Any] | None:
        with Session(self.engine) as session:
            row = session.get(LLMConfigRow, config_id)
            if row is None:
                return None
            return {
                "config_id": row.config_id,
                "name": row.name,
                "base_url": row.base_url,
                "model": row.model,
                "api_key": row.api_key,
                "temperature": row.temperature,
                "is_active": row.is_active,
            }

    def list_llm_configs(self) -> list[dict[str, Any]]:
        with Session(self.engine) as session:
            rows = session.scalars(select(LLMConfigRow)).all()
            return [
                {
                    "config_id": r.config_id,
                    "name": r.name,
                    "base_url": r.base_url,
                    "model": r.model,
                    "api_key": r.api_key,
                    "temperature": r.temperature,
                    "is_active": r.is_active,
                }
                for r in rows
            ]

    def get_active_llm_config(self) -> dict[str, Any] | None:
        with Session(self.engine) as session:
            row = session.scalars(
                select(LLMConfigRow).where(LLMConfigRow.is_active.is_(True))
            ).first()
            if row is None:
                return None
            return {
                "config_id": row.config_id,
                "name": row.name,
                "base_url": row.base_url,
                "model": row.model,
                "api_key": row.api_key,
                "temperature": row.temperature,
                "is_active": row.is_active,
            }

    def activate_llm_config(self, config_id: str) -> dict[str, Any] | None:
        with Session(self.engine) as session:
            target = session.get(LLMConfigRow, config_id)
            if target is None:
                return None
            for r in session.scalars(select(LLMConfigRow)).all():
                r.is_active = r.config_id == config_id
            session.commit()
        return self.get_llm_config(config_id)

    def delete_llm_config(self, config_id: str) -> bool:
        with Session(self.engine) as session:
            row = session.get(LLMConfigRow, config_id)
            if row is None:
                return False
            was_active = row.is_active
            session.delete(row)
            session.commit()
            if was_active:
                first_left = session.scalars(select(LLMConfigRow)).first()
                if first_left is not None:
                    first_left.is_active = True
                    session.commit()
            return True

    # ---------- ItemCatalog CRUD ----------

    def save_catalog_item(self, world_id: str, item_data: dict[str, Any]) -> dict[str, Any]:
        with Session(self.engine) as session:
            session.merge(
                ItemCatalogRow(
                    item_id=item_data["item_id"],
                    world_id=world_id,
                    rarity=item_data.get("rarity", "common"),
                    data=item_data,
                )
            )
            session.commit()
        return item_data

    def list_catalog_items(self, world_id: str | None = None) -> list[dict[str, Any]]:
        with Session(self.engine) as session:
            stmt = select(ItemCatalogRow)
            if world_id:
                stmt = stmt.where(ItemCatalogRow.world_id == world_id)
            rows = session.scalars(stmt).all()
            return [r.data for r in rows]

    # ---------- AppSetting CRUD ----------

    def get_setting(self, key: str) -> str | None:
        with Session(self.engine) as session:
            row = session.get(AppSettingRow, key)
            return row.value if row else None

    def set_setting(self, key: str, value: str) -> str:
        with Session(self.engine) as session:
            session.merge(AppSettingRow(key=key, value=value))
            session.commit()
        return value

    def delete_setting(self, key: str) -> None:
        with Session(self.engine) as session:
            row = session.get(AppSettingRow, key)
            if row is not None:
                session.delete(row)
                session.commit()

    # ---------- NarrativeLog CRUD ----------

    def append_narrative_log(
        self,
        role: str,
        text: str,
        *,
        rolls: list[dict[str, Any]] | None = None,
        state_changes: list[dict[str, Any]] | None = None,
        rule_error: str | None = None,
        timestamp: str | None = None,
    ) -> dict[str, Any]:
        ts = timestamp or datetime.now().strftime("%H:%M:%S")
        with Session(self.engine) as session:
            row = NarrativeLogRow(
                role=role,
                text=text,
                rolls=rolls or [],
                state_changes=state_changes or [],
                rule_error=rule_error,
                timestamp=ts,
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return {
                "id": f"log-{row.id}",
                "role": row.role,
                "text": row.text,
                "rolls": row.rolls or [],
                "stateChanges": row.state_changes or [],
                "ruleError": row.rule_error,
                "timestamp": row.timestamp,
            }

    def list_narrative_logs(self, limit: int = 100, recent_only: bool = False) -> list[dict[str, Any]]:
        with Session(self.engine) as session:
            if recent_only:
                stmt = select(NarrativeLogRow).order_by(NarrativeLogRow.id.desc()).limit(limit)
                rows = list(reversed(session.scalars(stmt).all()))
            else:
                stmt = select(NarrativeLogRow).order_by(NarrativeLogRow.id.asc()).limit(limit)
                rows = session.scalars(stmt).all()
            return [
                {
                    "id": f"log-{r.id}",
                    "role": r.role,
                    "text": r.text,
                    "rolls": r.rolls or [],
                    "stateChanges": r.state_changes or [],
                    "ruleError": r.rule_error,
                    "timestamp": r.timestamp,
                }
                for r in rows
            ]

    # ---------- AgentTrace CRUD ----------

    def save_agent_trace(self, trace: dict[str, Any]) -> dict[str, Any]:
        created_at = trace.get("created_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        trace_payload = {**trace, "created_at": created_at}
        with Session(self.engine) as session:
            session.merge(
                AgentTraceRow(
                    trace_id=trace_payload["trace_id"],
                    created_at=created_at,
                    user_input=str(trace_payload.get("user_input", "")),
                    status=str(trace_payload.get("status", "ok")),
                    fallback_reason=trace_payload.get("fallback_reason"),
                    total_ms=int(trace_payload.get("total_ms", 0)),
                    data=trace_payload,
                )
            )
            session.commit()
        return trace_payload

    def list_agent_traces(self, limit: int = 30) -> list[dict[str, Any]]:
        with Session(self.engine) as session:
            stmt = select(AgentTraceRow).order_by(AgentTraceRow.created_at.desc()).limit(limit)
            rows = session.scalars(stmt).all()
            return [r.data for r in rows]

    def get_agent_trace(self, trace_id: str) -> dict[str, Any] | None:
        with Session(self.engine) as session:
            row = session.get(AgentTraceRow, trace_id)
            return row.data if row else None

