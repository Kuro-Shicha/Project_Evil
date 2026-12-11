from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.pixel_icons import sanitize_icon


BASE_ATTR_VALUE = 30
TOTAL_ALLOCATION_POINTS = 60
MAX_PLAYER_SKILLS = 4
VALID_ATTRS = ("strength", "dexterity", "intelligence", "fortune", "will", "tolerance")
DEFAULT_ALLOCATION: dict[str, int] = {
    "strength": 15,
    "dexterity": 15,
    "intelligence": 10,
    "fortune": 10,
    "will": 5,
    "tolerance": 5,
}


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
    """玩家可调节的地图生成参数（支持更长远征路线，10~15 层可达 30~50 节点）"""

    num_layers: int = Field(default=9, ge=3, le=16, description="地图总层数（含起点层与终局层）")
    min_nodes_per_layer: int = Field(default=2, ge=1, le=4, description="中间每层最少节点数")
    max_nodes_per_layer: int = Field(default=4, ge=1, le=4, description="中间每层最多节点数")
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


def rotate_shape_matrix(shape: list[list[int]], rotation: int = 0) -> list[list[int]]:
    """将二维 0/1 形状矩阵顺时针旋转 90° * (rotation % 4)"""
    mat = [list(row) for row in shape]
    steps = rotation % 4
    for _ in range(steps):
        if not mat or not mat[0]:
            break
        rows_n = len(mat)
        cols_n = len(mat[0])
        mat = [[mat[rows_n - 1 - r][c] for r in range(rows_n)] for c in range(cols_n)]
    return mat


def normalize_shape_matrix(
    raw_shape: list[list[int]] | None, fallback_w: int = 1, fallback_h: int = 1
) -> list[list[int]]:
    """规范化 0/1 形状矩阵：补齐矩形、裁剪全 0 边缘、限制最大 6×6，空值回退为实心矩形"""
    if not raw_shape:
        w = max(1, min(6, fallback_w))
        h = max(1, min(6, fallback_h))
        return [[1] * w for _ in range(h)]

    cleaned_rows: list[list[int]] = []
    for row in raw_shape[:6]:
        if isinstance(row, list) and row:
            cleaned_rows.append([1 if int(v) else 0 for v in row[:6]])
    if not cleaned_rows:
        w = max(1, min(6, fallback_w))
        h = max(1, min(6, fallback_h))
        return [[1] * w for _ in range(h)]

    max_cols = max(len(r) for r in cleaned_rows)
    padded = [r + [0] * (max_cols - len(r)) for r in cleaned_rows]

    non_empty_rows = [i for i, r in enumerate(padded) if any(r)]
    if not non_empty_rows:
        w = max(1, min(6, fallback_w))
        h = max(1, min(6, fallback_h))
        return [[1] * w for _ in range(h)]
    r0, r1 = non_empty_rows[0], non_empty_rows[-1]
    trimmed_r = padded[r0 : r1 + 1]
    non_empty_cols = [c for c in range(max_cols) if any(row[c] for row in trimmed_r)]
    c0, c1 = non_empty_cols[0], non_empty_cols[-1]
    return [row[c0 : c1 + 1] for row in trimmed_r]


# 塔科夫式物品与二维网格背包（支持 L/T/Z/十字等不规则多格形状）
class Item(BaseModel):
    item_id: str = Field(..., description="物品实例唯一标识")
    name: str = Field(..., description="物品名称")
    description: str = Field(default="", description="物品描述")
    rarity: Literal["common", "rare", "epic"] = Field(default="common", description="品质")
    width: int = Field(default=1, ge=1, le=6, description="外接框宽度（列数）")
    height: int = Field(default=1, ge=1, le=6, description="外接框高度（行数）")
    shape: list[list[int]] = Field(
        default_factory=list,
        description="二维 0/1 形状矩阵（1=实占格，0=空缺格），为空时默认 width×height 实心矩形",
    )
    modifiers: dict[str, int] = Field(default_factory=dict, description="携带时提供的属性加成")
    item_type: Literal["gear", "consumable", "key"] = Field(
        default="gear", description="道具类型：gear(装备) / consumable(消耗品) / key(钥匙)"
    )
    heal_hp: int = Field(default=0, ge=0, description="消耗品回复的生命值")
    heal_mp: int = Field(default=0, ge=0, description="消耗品回复的魔力值")
    key_tag: str | None = Field(default=None, description="钥匙标识（用于开启对应锁具）")
    icon: list[list[int]] = Field(
        default_factory=list,
        description="8×8 像素图标矩阵（0透明/1靛蓝/2白/3红/4绿/5蓝/6黄），为空时按名称回退确定性图标",
    )

    @model_validator(mode="after")
    def _sync_shape_and_bounds(self) -> "Item":
        norm = normalize_shape_matrix(self.shape, fallback_w=self.width, fallback_h=self.height)
        self.shape = norm
        self.height = len(norm)
        self.width = len(norm[0])
        self.icon = sanitize_icon(
            self.icon, name=self.name, item_type=self.item_type, key_tag=self.key_tag
        )
        return self

    def get_rotated_shape(self, rotation: int = 0) -> list[list[int]]:
        return rotate_shape_matrix(self.shape, rotation)

    def get_cells(self, rotation: int = 0) -> list[tuple[int, int]]:
        """返回旋转后占据的相对 (dx, dy) 格坐标列表"""
        mat = self.get_rotated_shape(rotation)
        return [
            (c, r)
            for r, row in enumerate(mat)
            for c, val in enumerate(row)
            if val
        ]


class Skill(BaseModel):
    """由 LLM 动态生成、经后端确定性钳位校验的角色技能（角色最多携带 4 个）"""

    skill_id: str = Field(..., description="技能唯一标识")
    name: str = Field(..., description="技能名称")
    description: str = Field(default="", description="技能效果与风味描述")
    attr_name: Literal[
        "strength", "dexterity", "intelligence", "fortune", "will", "tolerance"
    ] = Field(default="strength", description="技能判定依赖的属性")
    mp_cost: int = Field(default=10, ge=4, le=30, description="施放消耗的魔力值")
    target_type: Literal["enemy", "self"] = Field(
        default="enemy", description="目标类型：enemy(敌方) / self(自身)"
    )
    effect_type: Literal["damage", "debuff_attack", "heal", "buff"] = Field(
        default="debuff_attack",
        description="技能类型：damage / debuff_attack / heal / buff",
    )
    damage_bonus: int = Field(default=0, ge=0, le=16, description="额外伤害加成")
    heal_amount: int = Field(default=0, ge=0, le=40, description="基础生命回复量")
    pierce_tolerance: bool = Field(default=False, description="是否穿透物理耐受（改受意志减免）")
    status_name: str | None = Field(default=None, description="附加的状态效果名")
    status_modifier: dict[str, int] = Field(
        default_factory=dict, description="附加状态的属性修正字典"
    )
    status_duration: int = Field(default=2, ge=1, le=5, description="状态持续回合数")
    synergy_role: Literal["setup", "detonate", "echo", "sustain"] = Field(
        default="setup",
        description="技能联动定位：setup(起手挂印) / detonate(引爆终结) / echo(连携追击) / sustain(共鸣续航)",
    )
    cooldown: int = Field(default=1, ge=0, le=3, description="施放后的冷却回合数（鼓励多技能轮转联动）")
    current_cooldown: int = Field(default=0, ge=0, le=3, description="当前剩余冷却回合数")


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
    x: int = Field(ge=0, description="外接框左上角列坐标 (0-based)")
    y: int = Field(ge=0, description="外接框左上角行坐标 (0-based)")
    rotated: bool = Field(default=False, description="兼容字段：是否旋转")
    rotation: int = Field(default=0, ge=0, le=3, description="顺时针旋转次数 0/1/2/3（每次 90°）")

    @model_validator(mode="after")
    def _sync_rotation(self) -> "PlacedItem":
        if self.rotation == 0 and self.rotated:
            self.rotation = 1
        self.rotation = self.rotation % 4
        self.rotated = self.rotation % 2 == 1
        return self

    def get_occupied_cells(self) -> list[tuple[int, int]]:
        """返回物品在背包网格中实际占据的绝对 (x, y) 坐标列表"""
        return [(self.x + dx, self.y + dy) for dx, dy in self.item.get_cells(self.rotation)]


class InventoryGrid(BaseModel):
    cols: int = Field(default=6, ge=2, le=12)
    rows: int = Field(default=5, ge=2, le=12)
    items: list[PlacedItem] = Field(default_factory=list, description="已放入格子的物品")
    pending_loot: list[Item] = Field(default_factory=list, description="待拾取的战利品暂存区")


class EnemyIntent(BaseModel):
    """敌人下回合行动意图预告（杀戮尖塔式明牌博弈核心）"""

    action_type: Literal[
        "power_attack", "agile_strike", "spell_cast", "intimidate", "guard_recover"
    ]
    label: str = Field(..., description="中文意图名（如 强力猛击 / 秘法冲击）")
    attr_name: str = Field(default="strength", description="该意图检定所用属性")
    estimated_damage: int = Field(default=0, ge=0, description="预计伤害值（0 表示非直伤意图）")
    summary: str = Field(default="", description="一句话效果预告（如 预计 14 伤 / 施加「震慑」）")


class ShopOffer(BaseModel):
    """行商补给站商品条目"""

    offer_id: str
    kind: Literal["item", "supply", "cleanse", "extra_dice"]
    label: str
    description: str = ""
    price: int = Field(ge=0)
    purchased: bool = False
    item: Item | None = None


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
    gold: int = Field(default=60, ge=0, description="远征货币（用于在行商节点购买遗物/补给/净化服务）")
    supplies: int = Field(default=8, ge=0, le=20, description="远征补给（行军/绕路/精英路线消耗）")
    max_supplies: int = Field(default=12, ge=1, le=20, description="补给携带上限")
    stress: int = Field(default=0, ge=0, le=100, description="压力值（0~100，高压力会削弱意志与运气，满 100 触发崩坏/顿悟检定）")
    max_stress: int = Field(default=100, ge=50, le=200, description="压力上限")
    is_alive: bool = True
    extra_dice: list[int] = Field(default_factory=list, description="额外骰子面数列表", max_length=5)
    status_effects: list[StatusEffect] = Field(default_factory=list, description="异常状态列表")
    skills: list[Skill] = Field(
        default_factory=list, description="角色已习得技能列表（最多 4 个）", max_length=MAX_PLAYER_SKILLS
    )
    pending_skills: list[Skill] = Field(
        default_factory=list, description="技能栏满 4 个时待选择替换或放弃的新领悟技能"
    )
    skill_reward_choices: list[Skill] = Field(
        default_factory=list, description="战斗/精英结算后的技能三选一候选池"
    )
    next_intent: EnemyIntent | None = Field(
        default=None, description="敌人下一回合明牌预告的行动意图"
    )
    combat_item_used_this_turn: bool = Field(
        default=False, description="本战斗回合是否已使用过 1 次免费快速道具"
    )
    last_skill_id: str | None = Field(
        default=None, description="本场战斗上一回合释放的技能 ID（用于触发连携接力/共鸣）"
    )
    inventory: InventoryGrid = Field(default_factory=InventoryGrid, description="塔科夫式二维格子物品栏")

    def get_effective_attributes(self) -> Attributes:
        # 计算应用异常状态 + 背包携带道具 + 玩家高压力惩罚后的有效属性
        effective_attrs = self.attributes.model_dump()
        for effect in self.status_effects:
            for attr, mod in effect.modifier.items():
                if attr in effective_attrs:
                    effective_attrs[attr] = max(0, min(100, effective_attrs[attr] + mod))
        for placed in self.inventory.items:
            for attr, mod in placed.item.modifiers.items():
                if attr in effective_attrs:
                    effective_attrs[attr] = max(0, min(100, effective_attrs[attr] + mod))
        if self.is_player:
            if self.stress >= 85:
                effective_attrs["will"] = max(0, effective_attrs["will"] - 10)
                effective_attrs["fortune"] = max(0, effective_attrs["fortune"] - 10)
            elif self.stress >= 60:
                effective_attrs["will"] = max(0, effective_attrs["will"] - 5)
                effective_attrs["fortune"] = max(0, effective_attrs["fortune"] - 5)
        return Attributes(**effective_attrs)

# 地图节点
class NodeType(Enum):
    # 地图节点类型：普通/精英/首领战、不期而遇、营火休整、行商补给、遗物宝箱
    COMBAT = "combat"
    EVENT = "event"
    TOWN = "town"
    SHOP = "shop"
    TREASURE = "treasure"


class EventType(str, Enum):
    # 节点到达时触发的事件类型
    COMBAT = "combat"
    ENCOUNTER = "encounter"
    REST = "rest"
    SHOP = "shop"
    TREASURE = "treasure"


class EventChoice(BaseModel):
    """事件节点的结构化有后果方案（每项绑定属性/资源代价、成功与失败效果）"""

    choice_id: str = Field(..., description="选项唯一标识")
    label: str = Field(..., description="简短直白行动名（如 拆解机关 / 强行突破 / 消耗补给绕行）")
    description: str = Field(default="", description="方案说明")
    choice_type: Literal["check", "cost", "retreat"] = Field(
        default="check", description="check(属性检定) / cost(消耗资源免检定) / retreat(稳妥撤退)"
    )
    attr_name: Literal[
        "strength", "dexterity", "intelligence", "fortune", "will", "tolerance"
    ] | None = Field(default=None, description="检定绑定属性")
    difficulty_mod: int = Field(default=0, ge=-15, le=20, description="相对节点难度的额外修正")
    supply_cost: int = Field(default=0, ge=0, le=5, description="需消耗的补给数")
    stress_delta_on_fail: int = Field(default=12, ge=0, le=40, description="失败或撤退增加的压力")
    hp_loss_on_fail: int = Field(default=8, ge=0, le=40, description="失败损失的生命")
    reward_type: Literal["loot", "rare_loot", "supply", "heal", "calm", "bypass"] = Field(
        default="loot", description="成功/执行后的主要收益类型"
    )
    success_preview: str = Field(default="", description="成功或执行效果预览")
    failure_preview: str = Field(default="", description="失败后果预览")


class NodeEvent(BaseModel):
    # 节点唯一触发的事件实例
    event_id: str = Field(..., description="事件实例唯一标识")
    event_type: EventType = Field(..., description="事件类型：combat / encounter / rest / shop / treasure")
    title: str = Field(..., description="事件标题")
    description: str = Field(default="", description="事件情境描述")
    resolved: bool = Field(default=False, description="事件是否已结束")
    choices: list[EventChoice] = Field(
        default_factory=list, description="遭遇事件提供的 2~3 个有后果方案"
    )
    shop_offers: list[ShopOffer] = Field(
        default_factory=list, description="行商节点商品列表"
    )
    treasure_choices: list[Item] = Field(
        default_factory=list, description="遗物宝箱 3 选 1 候选道具"
    )
    resolution_summary: str | None = Field(default=None, description="事件结算结果摘要")


class MapNode(BaseModel):
    # 地图节点
    node_id: str = Field(..., description="节点唯一标识")
    node_name: str = Field(..., description="节点名称")
    node_type: NodeType = Field(..., description="节点类型")
    description: str = Field(default="", description="节点情境与开放式描述")
    difficulty: int = Field(..., description="节点难度修正")
    risk_level: Literal["safe", "normal", "elite", "boss"] = Field(
        default="normal", description="路线风险等级：safe / normal / elite / boss"
    )
    reward_hint: Literal["none", "rest", "supply", "loot", "rare_loot"] = Field(
        default="none", description="路线奖励倾向：none / rest / supply / loot / rare_loot"
    )
    supply_cost: int = Field(default=1, ge=0, le=5, description="前往该节点消耗的远征补给")
    special_tag: str | None = Field(
        default=None, description="显式特殊标签（如 elite / ambush / sanctuary）"
    )
    town_services_used: int = Field(default=0, ge=0, description="城镇整备已使用次数")
    town_services_limit: int = Field(default=2, ge=1, le=5, description="城镇整备最大可用次数")
    neighbor_nodes: list[str] = Field(default_factory=list, description="相邻节点列表")
    enemy_ids: list[str] = Field(default_factory=list, description="节点绑定的敌人ID列表")
    visited: bool = Field(default=False, description="是否已访问")
    event_resolved: bool = Field(default=False, description="该节点事件是否已结束")
    active_event: NodeEvent | None = Field(default=None, description="当前节点触发的事件")
    layer: int = Field(default=0, description="分层地图所在层数（0 为起点，末层为终局）")
    is_boss_node: bool = Field(default=False, description="是否为终局首领节点")
    content_generated: bool = Field(default=True, description="节点名称与风貌是否已懒渲染生成")
    npcs: list[NpcInfo] = Field(default_factory=list, description="当前节点可对话的 NPC 列表")
    is_locked: bool = Field(default=False, description="节点入口是否上锁")
    required_key: str | None = Field(default=None, description="解锁该节点所需的钥匙标识")