from datetime import datetime
from pathlib import Path
from typing import Any
import uuid

from sqlalchemy import JSON, Boolean, Integer, LargeBinary, String, create_engine, delete, event, select, text, update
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
    """全局持久化设置（如自定义 DM 叙事提示词、独立 Embedding 配置，不随单局 reset 删除）"""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(String, default="")


class KnowledgeChunkRow(Base):
    """按世界观实例持久化的静态世界书/Lorebook 切片与向量缓存（不随单局 reset 删除）"""

    __tablename__ = "knowledge_chunks"

    chunk_id: Mapped[str] = mapped_column(String, primary_key=True)
    world_id: Mapped[str] = mapped_column(String, index=True)
    instance_id: Mapped[str] = mapped_column(String, index=True, default="")
    doc_name: Mapped[str] = mapped_column(String, default="")
    title: Mapped[str] = mapped_column(String, default="")
    content: Mapped[str] = mapped_column(String, default="")
    visibility: Mapped[str] = mapped_column(String, default="public")  # "public" | "gm_only"
    embedding_model: Mapped[str] = mapped_column(String, default="")
    embedding_dim: Mapped[int] = mapped_column(Integer, default=0)
    embedding_blob: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, default=None)
    updated_at: Mapped[str] = mapped_column(String, default="")


class WorldInstanceRow(Base):
    """世界库内部实例身份与版本号（区分删除后重建的同名世界，追踪模板与世界书变更）"""

    __tablename__ = "world_instances"

    world_id: Mapped[str] = mapped_column(String, primary_key=True)
    instance_id: Mapped[str] = mapped_column(String, index=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    content_digest: Mapped[str] = mapped_column(String, default="")
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[str] = mapped_column(String, default="")


class RunLoreChunkRow(Base):
    """单局冻结的世界书切片快照（开局复制后 RAG 只读此表，编辑/删除模板不影响进行中的对局）"""

    __tablename__ = "run_lore_chunks"

    run_id: Mapped[str] = mapped_column(String, primary_key=True)
    chunk_id: Mapped[str] = mapped_column(String, primary_key=True)
    world_id: Mapped[str] = mapped_column(String, default="")
    doc_name: Mapped[str] = mapped_column(String, default="")
    title: Mapped[str] = mapped_column(String, default="")
    content: Mapped[str] = mapped_column(String, default="")
    visibility: Mapped[str] = mapped_column(String, default="public")
    embedding_model: Mapped[str] = mapped_column(String, default="")
    embedding_dim: Mapped[int] = mapped_column(Integer, default=0)
    embedding_blob: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, default=None)
    updated_at: Mapped[str] = mapped_column(String, default="")


class MemoryFactRow(Base):
    """单局提炼的高信噪比长期事实记忆（随单局 reset 清空）"""

    __tablename__ = "memory_facts"

    fact_id: Mapped[str] = mapped_column(String, primary_key=True)
    node_id: Mapped[str] = mapped_column(String, default="")
    turn_index: Mapped[int] = mapped_column(Integer, default=0)
    importance: Mapped[int] = mapped_column(Integer, default=3)
    content: Mapped[str] = mapped_column(String, default="")
    embedding_model: Mapped[str] = mapped_column(String, default="")
    embedding_dim: Mapped[int] = mapped_column(Integer, default=0)
    embedding_blob: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, default=None)
    created_at: Mapped[str] = mapped_column(String, default="")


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
        self._ensure_schema_migrations()

    def _ensure_schema_migrations(self) -> None:
        """为旧版 SQLite 数据库安全补列，避免升级后查询失败。"""
        with self.engine.begin() as conn:
            cols = {
                row[1]
                for row in conn.execute(text("PRAGMA table_info(knowledge_chunks)")).fetchall()
            }
            if cols and "instance_id" not in cols:
                conn.execute(
                    text("ALTER TABLE knowledge_chunks ADD COLUMN instance_id VARCHAR DEFAULT ''")
                )

    def reset(self) -> None:
        """清空当前对局表（保留人物卡库、世界实例库、世界书与 LLM 配置库）"""
        game_tables = [
            WorldStateRow.__table__,
            EntityRow.__table__,
            MapNodeRow.__table__,
            GameEventRow.__table__,
            NarrativeLogRow.__table__,
            MemoryFactRow.__table__,
            RunLoreChunkRow.__table__,
        ]
        Base.metadata.drop_all(self.engine, tables=game_tables)
        Base.metadata.create_all(self.engine)

    def replace_active_run(
        self,
        *,
        run_id: str,
        version: int,
        action_count: int,
        current_node_id: str,
        entities: list[Entity],
        nodes: list[MapNode],
        meta: dict[str, Any],
        events: list[tuple[int, str, dict[str, Any]]] | None = None,
        run_lore_chunks: list[dict[str, Any]] | None = None,
    ) -> None:
        """在单个 SQLite 事务内原子替换活动对局；若任何写入失败，原对局完整保留。"""
        with Session(self.engine) as session:
            try:
                session.execute(delete(GameEventRow))
                session.execute(delete(NarrativeLogRow))
                session.execute(delete(MemoryFactRow))
                session.execute(delete(EntityRow))
                session.execute(delete(MapNodeRow))
                session.execute(delete(RunLoreChunkRow))
                session.execute(delete(WorldStateRow))

                session.add(
                    WorldStateRow(
                        id=1,
                        version=version,
                        action_count=action_count,
                        current_node_id=current_node_id,
                        meta=meta,
                    )
                )
                for ent in entities:
                    session.add(
                        EntityRow(
                            entity_id=ent.entity_id,
                            is_player=ent.is_player,
                            data=ent.model_dump(mode="json"),
                        )
                    )
                for node in nodes:
                    session.add(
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
                now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                for ch in run_lore_chunks or []:
                    session.add(
                        RunLoreChunkRow(
                            run_id=run_id,
                            chunk_id=str(ch["chunk_id"]),
                            world_id=str(ch.get("world_id", "")),
                            doc_name=str(ch.get("doc_name", "")),
                            title=str(ch.get("title", "")),
                            content=str(ch.get("content", "")),
                            visibility=str(ch.get("visibility", "public")),
                            embedding_model=str(ch.get("embedding_model", "")),
                            embedding_dim=int(ch.get("embedding_dim", 0)),
                            embedding_blob=ch.get("embedding_blob"),
                            updated_at=str(ch.get("updated_at") or now),
                        )
                    )
                session.commit()
            except Exception:
                session.rollback()
                raise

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

    @staticmethod
    def _llm_row_to_dict(row: LLMConfigRow) -> dict[str, Any]:
        return {
            "config_id": row.config_id,
            "name": row.name,
            "base_url": row.base_url,
            "model": row.model,
            "api_key": row.api_key,
            "temperature": row.temperature,
            "is_active": row.is_active,
        }

    def get_llm_config(self, config_id: str) -> dict[str, Any] | None:
        with Session(self.engine) as session:
            row = session.get(LLMConfigRow, config_id)
            return self._llm_row_to_dict(row) if row is not None else None

    def list_llm_configs(self) -> list[dict[str, Any]]:
        with Session(self.engine) as session:
            rows = session.scalars(select(LLMConfigRow)).all()
            return [self._llm_row_to_dict(r) for r in rows]

    def get_active_llm_config(self) -> dict[str, Any] | None:
        with Session(self.engine) as session:
            row = session.scalars(
                select(LLMConfigRow).where(LLMConfigRow.is_active.is_(True))
            ).first()
            return self._llm_row_to_dict(row) if row is not None else None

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

    @staticmethod
    def _narrative_row_to_dict(row: NarrativeLogRow) -> dict[str, Any]:
        return {
            "id": f"log-{row.id}",
            "role": row.role,
            "text": row.text,
            "rolls": row.rolls or [],
            "stateChanges": row.state_changes or [],
            "ruleError": row.rule_error,
            "timestamp": row.timestamp,
        }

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
            return self._narrative_row_to_dict(row)

    def list_narrative_logs(self, limit: int = 100, recent_only: bool = False) -> list[dict[str, Any]]:
        with Session(self.engine) as session:
            if recent_only:
                stmt = select(NarrativeLogRow).order_by(NarrativeLogRow.id.desc()).limit(limit)
                rows = list(reversed(session.scalars(stmt).all()))
            else:
                stmt = select(NarrativeLogRow).order_by(NarrativeLogRow.id.asc()).limit(limit)
                rows = session.scalars(stmt).all()
            return [self._narrative_row_to_dict(r) for r in rows]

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

    # ---------- WorldInstance CRUD ----------

    @staticmethod
    def _instance_row_to_dict(row: WorldInstanceRow) -> dict[str, Any]:
        return {
            "world_id": row.world_id,
            "instance_id": row.instance_id,
            "revision": int(row.revision or 1),
            "content_digest": row.content_digest or "",
            "is_deleted": bool(row.is_deleted),
            "updated_at": row.updated_at or "",
        }

    def get_world_instance(self, world_id: str) -> dict[str, Any] | None:
        with Session(self.engine) as session:
            row = session.get(WorldInstanceRow, world_id)
            return self._instance_row_to_dict(row) if row is not None else None

    def sync_world_instance(
        self,
        world_id: str,
        content_digest: str,
        *,
        create_new: bool = False,
        bump_revision: bool = False,
    ) -> dict[str, Any]:
        """
        同步世界实例的内部身份与 revision：
        - 首次登记或已删除后重新创建（create_new / row.is_deleted）时生成全新 instance_id（旧世界书不自动复用）
        - 外部修改 JSON（content_digest 变化）或显式保存/更新世界书时递增 revision
        """
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with Session(self.engine) as session:
            row = session.get(WorldInstanceRow, world_id)
            if row is None or row.is_deleted or create_new:
                new_instance_id = f"inst_{uuid.uuid4().hex[:12]}"
                new_row = WorldInstanceRow(
                    world_id=world_id,
                    instance_id=new_instance_id,
                    revision=1,
                    content_digest=content_digest,
                    is_deleted=False,
                    updated_at=now,
                )
                session.merge(new_row)
                session.commit()
                return self._instance_row_to_dict(new_row)

            changed = False
            if content_digest and row.content_digest != content_digest:
                row.content_digest = content_digest
                row.revision = int(row.revision or 1) + 1
                changed = True
            elif bump_revision:
                row.revision = int(row.revision or 1) + 1
                changed = True
            if changed:
                row.updated_at = now
                session.commit()
            return self._instance_row_to_dict(row)

    def mark_world_instance_deleted(self, world_id: str) -> dict[str, Any] | None:
        """将世界实例标记为已删除（不级联清除进行中对局冻结的资料）。"""
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with Session(self.engine) as session:
            row = session.get(WorldInstanceRow, world_id)
            if row is None:
                return None
            row.is_deleted = True
            row.updated_at = now
            session.commit()
            return self._instance_row_to_dict(row)

    # ---------- KnowledgeChunk (Lorebook) CRUD ----------

    def save_knowledge_chunks(self, chunks: list[dict[str, Any]]) -> int:
        if not chunks:
            return 0
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with Session(self.engine) as session:
            for item in chunks:
                session.merge(
                    KnowledgeChunkRow(
                        chunk_id=str(item["chunk_id"]),
                        world_id=str(item["world_id"]),
                        instance_id=str(item.get("instance_id", "")),
                        doc_name=str(item.get("doc_name", "")),
                        title=str(item.get("title", "")),
                        content=str(item.get("content", "")),
                        visibility=str(item.get("visibility", "public")),
                        embedding_model=str(item.get("embedding_model", "")),
                        embedding_dim=int(item.get("embedding_dim", 0)),
                        embedding_blob=item.get("embedding_blob"),
                        updated_at=str(item.get("updated_at") or now),
                    )
                )
            session.commit()
        return len(chunks)

    def list_knowledge_chunks(
        self,
        world_id: str,
        *,
        instance_id: str | None = None,
        visibilities: tuple[str, ...] | None = None,
    ) -> list[dict[str, Any]]:
        with Session(self.engine) as session:
            stmt = select(KnowledgeChunkRow).where(KnowledgeChunkRow.world_id == world_id)
            if instance_id is not None:
                stmt = stmt.where(KnowledgeChunkRow.instance_id == instance_id)
            if visibilities:
                stmt = stmt.where(KnowledgeChunkRow.visibility.in_(visibilities))
            rows = session.scalars(stmt).all()
            return [
                {
                    "chunk_id": r.chunk_id,
                    "world_id": r.world_id,
                    "instance_id": r.instance_id or "",
                    "doc_name": r.doc_name,
                    "title": r.title,
                    "content": r.content,
                    "visibility": r.visibility,
                    "embedding_model": r.embedding_model,
                    "embedding_dim": r.embedding_dim,
                    "embedding_blob": r.embedding_blob,
                    "updated_at": r.updated_at,
                }
                for r in rows
            ]

    def delete_knowledge_chunks(
        self,
        world_id: str,
        doc_name: str | None = None,
        *,
        instance_id: str | None = None,
    ) -> int:
        with Session(self.engine) as session:
            stmt = select(KnowledgeChunkRow).where(KnowledgeChunkRow.world_id == world_id)
            if instance_id is not None:
                stmt = stmt.where(KnowledgeChunkRow.instance_id == instance_id)
            if doc_name is not None:
                stmt = stmt.where(KnowledgeChunkRow.doc_name == doc_name)
            rows = session.scalars(stmt).all()
            count = len(rows)
            for row in rows:
                session.delete(row)
            session.commit()
            return count

    def list_run_lore_chunks(
        self,
        run_id: str,
        *,
        visibilities: tuple[str, ...] | None = None,
    ) -> list[dict[str, Any]]:
        with Session(self.engine) as session:
            stmt = select(RunLoreChunkRow).where(RunLoreChunkRow.run_id == run_id)
            if visibilities:
                stmt = stmt.where(RunLoreChunkRow.visibility.in_(visibilities))
            rows = session.scalars(stmt).all()
            return [
                {
                    "chunk_id": r.chunk_id,
                    "world_id": r.world_id,
                    "doc_name": r.doc_name,
                    "title": r.title,
                    "content": r.content,
                    "visibility": r.visibility,
                    "embedding_model": r.embedding_model,
                    "embedding_dim": r.embedding_dim,
                    "embedding_blob": r.embedding_blob,
                    "updated_at": r.updated_at,
                }
                for r in rows
            ]

    # ---------- MemoryFact CRUD ----------

    def save_memory_fact(self, fact: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        payload = {
            "fact_id": str(fact["fact_id"]),
            "node_id": str(fact.get("node_id", "")),
            "turn_index": int(fact.get("turn_index", 0)),
            "importance": int(fact.get("importance", 3)),
            "content": str(fact.get("content", "")),
            "embedding_model": str(fact.get("embedding_model", "")),
            "embedding_dim": int(fact.get("embedding_dim", 0)),
            "embedding_blob": fact.get("embedding_blob"),
            "created_at": str(fact.get("created_at") or now),
        }
        with Session(self.engine) as session:
            session.merge(MemoryFactRow(**payload))
            session.commit()
        return payload

    def list_memory_facts(self, limit: int = 100) -> list[dict[str, Any]]:
        with Session(self.engine) as session:
            stmt = select(MemoryFactRow).order_by(MemoryFactRow.turn_index.desc()).limit(limit)
            rows = session.scalars(stmt).all()
            return [
                {
                    "fact_id": r.fact_id,
                    "node_id": r.node_id,
                    "turn_index": r.turn_index,
                    "importance": r.importance,
                    "content": r.content,
                    "embedding_model": r.embedding_model,
                    "embedding_dim": r.embedding_dim,
                    "embedding_blob": r.embedding_blob,
                    "created_at": r.created_at,
                }
                for r in rows
            ]

