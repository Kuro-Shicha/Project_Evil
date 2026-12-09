from pathlib import Path
from typing import Any

from sqlalchemy import JSON, Integer, String, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from app.core.models import Entity, MapNode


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


# ==================== Mapper / Repository ====================


class GameStore:
    def __init__(self, db_url: str = "sqlite:///data/game.db"):
        if db_url.startswith("sqlite:///") and db_url != "sqlite:///:memory:":
            db_file = Path(db_url.removeprefix("sqlite:///"))
            db_file.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(db_url)
        Base.metadata.create_all(self.engine)

    def reset(self) -> None:
        """清空当前对局表（保留人物卡库与 LLM 配置库）"""
        game_tables = [
            WorldStateRow.__table__,
            EntityRow.__table__,
            MapNodeRow.__table__,
            GameEventRow.__table__,
        ]
        Base.metadata.drop_all(self.engine, tables=game_tables)
        Base.metadata.create_all(self.engine)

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


if __name__ == "__main__":
    from app.core.models import Attributes, NodeType

    store = GameStore("sqlite:///:memory:")

    # 1. 测试 WorldState
    store.save_world(version=0, action_count=0, current_node_id="town_1")
    assert store.get_world() == {"version": 0, "action_count": 0, "current_node_id": "town_1"}

    # 2. 测试 Entity 增/查/改
    attrs = Attributes.from_player_allocation(strength=20, dexterity=20, fortune=20)
    player = Entity(
        entity_id="player_1",
        name="艾伦",
        is_player=True,
        attributes=attrs,
        hp=80,
        max_hp=80,
        mp=40,
        max_mp=40,
    )
    store.save_entity(player)
    loaded = store.get_entity("player_1")
    assert loaded == player

    player.hp = 65
    store.save_entity(player)
    assert store.get_entity("player_1").hp == 65

    # 3. 测试 MapNode（含枚举序列化与反序列化）
    town = MapNode(
        node_id="town_1",
        node_name="灰烬酒馆",
        node_type=NodeType.TOWN,
        difficulty=0,
        neighbor_nodes=["event_1"],
        visited=True,
    )
    store.save_node(town)
    assert store.get_node("town_1") == town

    # 4. 测试 GameEvent
    store.append_event(version=1, event_type="move", payload={"to": "event_1"})
    assert len(store.list_events()) == 1

    print("GameStore 全部 CRUD 自测通过！")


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


if __name__ == "__main__":
    from app.core.models import Attributes, NodeType

    store = GameStore("sqlite:///:memory:")

    # 1. 测试 WorldState
    store.save_world(version=0, action_count=0, current_node_id="town_1")
    assert store.get_world() == {"version": 0, "action_count": 0, "current_node_id": "town_1"}

    # 2. 测试 Entity 增/查/改
    attrs = Attributes.from_player_allocation(strength=20, dexterity=20, fortune=20)
    player = Entity(
        entity_id="player_1",
        name="艾伦",
        is_player=True,
        attributes=attrs,
        hp=80,
        max_hp=80,
        mp=40,
        max_mp=40,
    )
    store.save_entity(player)
    loaded = store.get_entity("player_1")
    assert loaded == player

    player.hp = 65
    store.save_entity(player)
    assert store.get_entity("player_1").hp == 65

    # 3. 测试 MapNode（含枚举序列化与反序列化）
    town = MapNode(
        node_id="town_1",
        node_name="灰烬酒馆",
        node_type=NodeType.TOWN,
        difficulty=0,
        neighbor_nodes=["event_1"],
        visited=True,
    )
    store.save_node(town)
    assert store.get_node("town_1") == town

    # 4. 测试 GameEvent
    store.append_event(version=1, event_type="move", payload={"to": "event_1"})
    assert len(store.list_events()) == 1

    print("GameStore 全部 CRUD 自测通过！")