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


# ==================== Mapper / Repository ====================


class GameStore:
    def __init__(self, db_url: str = "sqlite:///data/game.db"):
        if db_url.startswith("sqlite:///") and db_url != "sqlite:///:memory:":
            db_file = Path(db_url.removeprefix("sqlite:///"))
            db_file.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(db_url)
        Base.metadata.create_all(self.engine)

    def reset(self) -> None:
        """清空并重建所有表（用于重开新局或测试）"""
        Base.metadata.drop_all(self.engine)
        Base.metadata.create_all(self.engine)

    # ---------- WorldState CRUD ----------

    def save_world(self, version: int, action_count: int, current_node_id: str) -> None:
        with Session(self.engine) as session:
            session.merge(
                WorldStateRow(
                    id=1,
                    version=version,
                    action_count=action_count,
                    current_node_id=current_node_id,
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