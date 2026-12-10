from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


BASE_ATTR_VALUE = 30
TOTAL_ALLOCATION_POINTS = 60
MAX_PLAYER_SKILLS = 4


class NodeWeightConfig(BaseModel):
    """中间层节点类型生成权重（城镇/事件/战斗）"""

    town: float = Field(default=0.15, ge=0.0, le=1.0, description="城镇/休整节点权重")
    event: float = Field(default=0.42, ge=0.0, le=1.0, description="奇遇/事件节点权重")
    combat: float = Field(default=0.43, ge=0.0, le=1.0, description="战斗节点权重")

    @model_validator(mode="after")
    def _ensure_positive_sum(self) -> "NodeWeightConfig":
        if self.town + self.event + self.combat <= 0:
            raise ValueError("节点类型权重之和必须大于 0")
        return self


class MapGenConfig(BaseModel):
    """玩家可调节的地图生成参数"""

    num_layers: int = Field(default=5, ge=3, le=8, description="地图总层数（含起点层与终局层）")
    min_nodes_per_layer: int = Field(default=2, ge=1, le=4, description="中间每层最少节点数")
    max_nodes_per_layer: int = Field(default=3, ge=1, le=4, description="中间每层最多节点数")
    node_weights: NodeWeightConfig = Field(
        default_factory=NodeWeightConfig, description="节点类型权重"
    )
    enemy_strength: float = Field(
        default=1.0, ge=0.5, le=2.0, description="敌人强度倍率（0.5 ~ 2.0）"
    )

    @model_validator(mode="after")
    def _ensure_node_count_order(self) -> "MapGenConfig":
        if self.max_nodes_per_layer < self.min_nodes_per_layer:
            self.max_nodes_per_layer = self.min_nodes_per_layer
        return self


class Attributes(BaseModel):
    # 角色属性
    strength: int= Field(ge=0, le=100)
    dexterity: int= Field(ge=0, le=100)
    intelligence: int= Field(ge=0, le=100)
    fortune: int= Field(ge=0, le=100)
    will: int= Field(ge=0, le=100)
    tolerance: int= Field(ge=0, le=100)
    #锁定属性，不可改变
    model_config = ConfigDict(frozen=True)   

    @classmethod
    def from_player_allocation(cls, **allocation):
        # 初始化属性
        base = {name: BASE_ATTR_VALUE for name in cls.model_fields}
        # 校验玩家分配的属性值
        total_points = sum(allocation.values())
        if total_points != TOTAL_ALLOCATION_POINTS:
            raise ValueError(f"分配的属性点总和必须为 {TOTAL_ALLOCATION_POINTS}")
        for attr, value in allocation.items():
            if attr not in base:
                raise ValueError(f"未知属性: {attr}")
            if not (0 <= value <= 100):
                raise ValueError(f"{attr} 的属性值必须在 0 到 100 之间")

        # 将基础属性与分配的属性值合并
        for attr, value in allocation.items():
            base[attr] += value

        return cls(**base)

    @classmethod
    def preview_from_allocation(cls, allocation: dict[str, int]) -> dict:
        """供前端建卡面板实时读取后端权威衍生数值（不要求点数已分满）"""
        clean_alloc: dict[str, int] = {}
        final_attrs: dict[str, int] = {}
        for name in cls.model_fields:
            val = max(0, min(100 - BASE_ATTR_VALUE, int(allocation.get(name, 0))))
            clean_alloc[name] = val
            final_attrs[name] = max(0, min(100, BASE_ATTR_VALUE + val))
        attrs_obj = cls(**final_attrs)
        max_hp, max_mp = calculate_derived_vitals(attrs_obj)
        used_points = sum(clean_alloc.values())
        return {
            "base_attr": BASE_ATTR_VALUE,
            "total_points": TOTAL_ALLOCATION_POINTS,
            "used_points": used_points,
            "remaining_points": TOTAL_ALLOCATION_POINTS - used_points,
            "attributes": final_attrs,
            "max_hp": max_hp,
            "max_mp": max_mp,
        }


def calculate_derived_vitals(attrs: Attributes) -> tuple[int, int]:
    """全项目唯一权威的生命值与魔力值上限计算公式"""
    max_hp = 50 + attrs.tolerance * 2
    max_mp = 50 + attrs.intelligence
    return max_hp, max_mp

# 异常状态
class StatusEffect(BaseModel):
    # 异常状态属性修正
    name: str = Field(..., description="异常状态名称")
    modifier: dict[str, int] = Field(..., description="属性修正字典，如 {'strength': -10, 'dexterity': -5}")
    duration: int = Field(..., description="持续回合数，-1 表示永久")


# 塔科夫式物品与二维网格背包
class Item(BaseModel):
    item_id: str = Field(..., description="物品实例唯一标识")
    name: str = Field(..., description="物品名称")
    description: str = Field(default="", description="物品描述")
    rarity: Literal["common", "rare", "epic"] = Field(default="common", description="品质")
    width: int = Field(default=1, ge=1, le=6, description="默认占宽（列数）")
    height: int = Field(default=1, ge=1, le=6, description="默认占高（行数）")
    modifiers: dict[str, int] = Field(default_factory=dict, description="携带时提供的属性加成")
    item_type: Literal["gear", "consumable", "key"] = Field(
        default="gear", description="道具类型：gear(装备) / consumable(消耗品) / key(钥匙)"
    )
    heal_hp: int = Field(default=0, ge=0, description="消耗品回复的生命值")
    heal_mp: int = Field(default=0, ge=0, description="消耗品回复的魔力值")
    key_tag: str | None = Field(default=None, description="钥匙标识（用于开启对应锁具）")


class Skill(BaseModel):
    """由 LLM 动态生成、经后端确定性钳位校验的角色技能（角色最多携带 4 个）"""

    skill_id: str = Field(..., description="技能唯一标识")
    name: str = Field(..., description="技能名称")
    description: str = Field(default="", description="技能效果与风味描述")
    attr_name: Literal[
        "strength", "dexterity", "intelligence", "fortune", "will", "tolerance"
    ] = Field(default="strength", description="技能判定依赖的属性")
    mp_cost: int = Field(default=10, ge=6, le=30, description="施放消耗的魔力值")
    target_type: Literal["enemy", "self"] = Field(
        default="enemy", description="目标类型：enemy(敌方) / self(自身)"
    )
    effect_type: Literal["damage", "debuff_attack", "heal", "buff"] = Field(
        default="debuff_attack",
        description="技能类型：damage / debuff_attack / heal / buff",
    )
    damage_bonus: int = Field(default=0, ge=0, le=12, description="额外伤害加成")
    heal_amount: int = Field(default=0, ge=0, le=35, description="基础生命回复量")
    pierce_tolerance: bool = Field(default=False, description="是否穿透物理耐受（改受意志减免）")
    status_name: str | None = Field(default=None, description="附加的状态效果名")
    status_modifier: dict[str, int] = Field(
        default_factory=dict, description="附加状态的属性修正字典"
    )
    status_duration: int = Field(default=2, ge=1, le=4, description="状态持续回合数")


class NpcInfo(BaseModel):
    """节点内的可交互 NPC"""

    npc_id: str = Field(..., description="NPC 唯一标识")
    name: str = Field(..., description="NPC 名称")
    role: str = Field(default="旅人", description="身份/职业")
    description: str = Field(default="", description="外貌与背景描述")
    dialogue_hint: str = Field(default="", description="可供 DM 参考的情报或口吻提示")
    is_alive: bool = Field(default=True, description="是否存活")


class PlacedItem(BaseModel):
    item: Item
    x: int = Field(ge=0, description="左上角列坐标 (0-based)")
    y: int = Field(ge=0, description="左上角行坐标 (0-based)")
    rotated: bool = Field(default=False, description="是否旋转90度")

    @property
    def effective_width(self) -> int:
        return self.item.height if self.rotated else self.item.width

    @property
    def effective_height(self) -> int:
        return self.item.width if self.rotated else self.item.height


class InventoryGrid(BaseModel):
    cols: int = Field(default=6, ge=2, le=12)
    rows: int = Field(default=5, ge=2, le=12)
    items: list[PlacedItem] = Field(default_factory=list, description="已放入格子的物品")
    pending_loot: list[Item] = Field(default_factory=list, description="待拾取的战利品暂存区")


# 实体类
class Entity(BaseModel):
    # 游戏实体（角色、NPC 等）
    entity_id: str = Field(..., description="实体唯一标识")
    name: str = Field(..., description="实体名称")
    is_player: bool = Field(..., description="是否是自机角色")
    attributes: Attributes = Field(..., description="实体属性")
    hp: int = Field(..., description="生命值")
    max_hp: int = Field(..., description="最大生命值")
    mp: int = Field(..., description="魔法值")
    max_mp: int = Field(..., description="最大魔法值")
    is_alive: bool = True
    extra_dice: list[int] = Field(default_factory=list, description="额外骰子面数列表", max_length=5)
    status_effects: list[StatusEffect] = Field(default_factory=list, description="异常状态列表")
    skills: list[Skill] = Field(
        default_factory=list, description="角色已习得技能列表（最多 4 个）", max_length=MAX_PLAYER_SKILLS
    )
    pending_skills: list[Skill] = Field(
        default_factory=list, description="技能栏满 4 个时待选择替换或放弃的新领悟技能"
    )
    inventory: InventoryGrid = Field(default_factory=InventoryGrid, description="塔科夫式二维格子物品栏")

    def get_effective_attributes(self) -> Attributes:
        # 计算应用异常状态 + 背包携带道具加成后的有效属性
        effective_attrs = self.attributes.model_dump()
        for effect in self.status_effects:
            for attr, mod in effect.modifier.items():
                if attr in effective_attrs:
                    effective_attrs[attr] = max(0, min(100, effective_attrs[attr] + mod))
        for placed in self.inventory.items:
            for attr, mod in placed.item.modifiers.items():
                if attr in effective_attrs:
                    effective_attrs[attr] = max(0, min(100, effective_attrs[attr] + mod))
        return Attributes(**effective_attrs)

# 地图节点
class NodeType(Enum):
    # 地图节点类型（仅决定到达时不同随机事件的生成概率）
    COMBAT = "combat"
    EVENT = "event"
    TOWN = "town"


class EventType(str, Enum):
    # 节点到达时随机触发的事件类型
    COMBAT = "combat"
    ENCOUNTER = "encounter"
    REST = "rest"


class NodeEvent(BaseModel):
    # 节点唯一触发的随机事件实例
    event_id: str = Field(..., description="事件实例唯一标识")
    event_type: EventType = Field(..., description="随机事件类型：combat / encounter / rest")
    title: str = Field(..., description="随机事件标题")
    description: str = Field(default="", description="随机事件情境描述")
    resolved: bool = Field(default=False, description="事件是否已结束")


class MapNode(BaseModel):
    # 地图节点
    node_id: str = Field(..., description="节点唯一标识")
    node_name: str = Field(..., description="节点名称")
    node_type: NodeType = Field(..., description="节点类型")
    description: str = Field(default="", description="节点情境与开放式描述")
    difficulty: int = Field(..., description="节点难度修正")
    neighbor_nodes: list[str] = Field(default_factory=list, description="相邻节点列表")
    enemy_ids: list[str] = Field(default_factory=list, description="节点绑定的敌人ID列表")
    visited: bool = Field(default=False, description="是否已访问")
    event_resolved: bool = Field(default=False, description="该节点随机事件是否已结束")
    active_event: NodeEvent | None = Field(default=None, description="当前节点触发的随机事件")
    layer: int = Field(default=0, description="分层地图所在层数（0 为起点，末层为终局）")
    is_boss_node: bool = Field(default=False, description="是否为终局首领节点")
    content_generated: bool = Field(default=True, description="节点名称与风貌是否已懒渲染生成")
    npcs: list[NpcInfo] = Field(default_factory=list, description="当前节点可对话的 NPC 列表")
    is_locked: bool = Field(default=False, description="节点入口是否上锁")
    required_key: str | None = Field(default=None, description="解锁该节点所需的钥匙标识")