"""8-bit 像素图标：调色板索引矩阵（0 透明 / 1 靛蓝 / 2 白 / 3 红 / 4 绿 / 5 蓝 / 6 黄）"""

from typing import Any

ICON_SIZE = 8
ICON_PALETTE_MAX = 6

# 确定性兜底图标库：按物品名关键词 / 类型挑选，保证旧存档与 LLM 失败时都有图标
_FALLBACK_ICONS: dict[str, list[list[int]]] = {
    "potion": [
        [0, 0, 0, 1, 1, 0, 0, 0],
        [0, 0, 0, 1, 1, 0, 0, 0],
        [0, 0, 1, 2, 2, 1, 0, 0],
        [0, 0, 1, 2, 2, 1, 0, 0],
        [0, 1, 2, 3, 3, 2, 1, 0],
        [0, 1, 3, 3, 3, 3, 1, 0],
        [0, 1, 3, 3, 3, 3, 1, 0],
        [0, 0, 1, 1, 1, 1, 0, 0],
    ],
    "blade": [
        [0, 0, 0, 0, 0, 0, 1, 2],
        [0, 0, 0, 0, 0, 1, 2, 1],
        [0, 0, 0, 0, 1, 2, 1, 0],
        [0, 0, 0, 1, 2, 1, 0, 0],
        [0, 1, 1, 2, 1, 0, 0, 0],
        [0, 0, 1, 1, 0, 0, 0, 0],
        [0, 1, 3, 1, 0, 0, 0, 0],
        [1, 3, 0, 0, 0, 0, 0, 0],
    ],
    "gun": [
        [0, 0, 0, 0, 0, 0, 0, 0],
        [0, 1, 1, 1, 1, 1, 1, 0],
        [0, 1, 2, 2, 2, 2, 1, 6],
        [0, 1, 1, 1, 1, 1, 1, 0],
        [0, 0, 1, 1, 0, 0, 0, 0],
        [0, 0, 1, 1, 0, 0, 0, 0],
        [0, 0, 1, 1, 0, 0, 0, 0],
        [0, 0, 0, 0, 0, 0, 0, 0],
    ],
    "key": [
        [0, 0, 6, 6, 6, 0, 0, 0],
        [0, 6, 6, 0, 6, 6, 0, 0],
        [0, 6, 6, 0, 6, 6, 0, 0],
        [0, 0, 6, 6, 6, 0, 0, 0],
        [0, 0, 0, 6, 0, 0, 0, 0],
        [0, 0, 0, 6, 6, 0, 0, 0],
        [0, 0, 0, 6, 0, 0, 0, 0],
        [0, 0, 0, 6, 6, 0, 0, 0],
    ],
    "chip": [
        [0, 1, 0, 1, 1, 0, 1, 0],
        [1, 4, 4, 4, 4, 4, 4, 1],
        [0, 4, 1, 1, 1, 1, 4, 0],
        [1, 4, 1, 2, 2, 1, 4, 1],
        [1, 4, 1, 2, 2, 1, 4, 1],
        [0, 4, 1, 1, 1, 1, 4, 0],
        [1, 4, 4, 4, 4, 4, 4, 1],
        [0, 1, 0, 1, 1, 0, 1, 0],
    ],
    "relic": [
        [0, 0, 0, 6, 6, 0, 0, 0],
        [0, 0, 0, 6, 6, 0, 0, 0],
        [0, 6, 6, 6, 6, 6, 6, 0],
        [0, 6, 6, 6, 6, 6, 6, 0],
        [0, 0, 0, 6, 6, 0, 0, 0],
        [0, 0, 0, 6, 6, 0, 0, 0],
        [0, 0, 0, 6, 6, 0, 0, 0],
        [0, 0, 0, 6, 6, 0, 0, 0],
    ],
    "crate": [
        [1, 1, 1, 1, 1, 1, 1, 1],
        [1, 2, 2, 2, 2, 2, 2, 1],
        [1, 2, 1, 2, 2, 1, 2, 1],
        [1, 2, 2, 2, 2, 2, 2, 1],
        [1, 2, 2, 2, 2, 2, 2, 1],
        [1, 2, 1, 2, 2, 1, 2, 1],
        [1, 2, 2, 2, 2, 2, 2, 1],
        [1, 1, 1, 1, 1, 1, 1, 1],
    ],
    "axe": [
        [0, 0, 1, 1, 1, 0, 0, 0],
        [0, 1, 2, 2, 1, 1, 0, 0],
        [0, 1, 2, 2, 3, 1, 0, 0],
        [0, 0, 1, 1, 3, 1, 0, 0],
        [0, 0, 0, 0, 3, 1, 0, 0],
        [0, 0, 0, 0, 3, 1, 0, 0],
        [0, 0, 0, 0, 3, 1, 0, 0],
        [0, 0, 0, 0, 1, 1, 0, 0],
    ],
    "staff": [
        [0, 0, 0, 0, 0, 5, 5, 0],
        [0, 0, 0, 0, 5, 6, 5, 0],
        [0, 0, 0, 0, 1, 5, 0, 0],
        [0, 0, 0, 1, 3, 0, 0, 0],
        [0, 0, 1, 3, 0, 0, 0, 0],
        [0, 1, 3, 0, 0, 0, 0, 0],
        [1, 3, 0, 0, 0, 0, 0, 0],
        [1, 0, 0, 0, 0, 0, 0, 0],
    ],
    "shield": [
        [0, 1, 1, 1, 1, 1, 1, 0],
        [1, 2, 2, 5, 5, 2, 2, 1],
        [1, 2, 5, 6, 6, 5, 2, 1],
        [1, 2, 5, 6, 6, 5, 2, 1],
        [1, 2, 2, 5, 5, 2, 2, 1],
        [0, 1, 2, 5, 5, 2, 1, 0],
        [0, 0, 1, 2, 2, 1, 0, 0],
        [0, 0, 0, 1, 1, 0, 0, 0],
    ],
    "armor": [
        [0, 1, 1, 0, 0, 1, 1, 0],
        [1, 2, 2, 1, 1, 2, 2, 1],
        [1, 2, 5, 2, 2, 5, 2, 1],
        [0, 1, 2, 2, 2, 2, 1, 0],
        [0, 1, 2, 6, 6, 2, 1, 0],
        [0, 1, 2, 2, 2, 2, 1, 0],
        [0, 1, 5, 2, 2, 5, 1, 0],
        [0, 1, 1, 1, 1, 1, 1, 0],
    ],
    "ring": [
        [0, 0, 0, 5, 5, 0, 0, 0],
        [0, 0, 5, 2, 5, 0, 0, 0],
        [0, 0, 6, 6, 6, 6, 0, 0],
        [0, 6, 1, 0, 0, 1, 6, 0],
        [0, 6, 0, 0, 0, 0, 6, 0],
        [0, 6, 1, 0, 0, 1, 6, 0],
        [0, 0, 6, 6, 6, 6, 0, 0],
        [0, 0, 0, 0, 0, 0, 0, 0],
    ],
    "scroll": [
        [0, 1, 1, 1, 1, 1, 1, 0],
        [1, 6, 2, 2, 2, 2, 6, 1],
        [0, 1, 2, 1, 1, 2, 1, 0],
        [0, 1, 2, 2, 2, 2, 1, 0],
        [0, 1, 2, 1, 1, 2, 1, 0],
        [0, 1, 2, 2, 2, 2, 1, 0],
        [1, 6, 2, 2, 2, 2, 6, 1],
        [0, 1, 1, 1, 1, 1, 1, 0],
    ],
    "gem": [
        [0, 0, 1, 1, 1, 1, 0, 0],
        [0, 1, 5, 2, 5, 5, 1, 0],
        [1, 5, 2, 5, 5, 5, 5, 1],
        [1, 5, 5, 5, 5, 5, 5, 1],
        [0, 1, 5, 5, 5, 5, 1, 0],
        [0, 0, 1, 5, 5, 1, 0, 0],
        [0, 0, 0, 1, 1, 0, 0, 0],
        [0, 0, 0, 0, 0, 0, 0, 0],
    ],
    "boot": [
        [0, 0, 1, 1, 1, 0, 0, 0],
        [0, 0, 1, 3, 1, 0, 0, 0],
        [0, 0, 1, 3, 1, 0, 0, 0],
        [0, 0, 1, 3, 1, 0, 0, 0],
        [0, 0, 1, 3, 1, 1, 0, 0],
        [0, 1, 3, 3, 3, 3, 1, 0],
        [0, 1, 1, 1, 1, 1, 1, 0],
        [0, 0, 0, 0, 0, 0, 0, 0],
    ],
}

ICON_TYPES: tuple[str, ...] = tuple(_FALLBACK_ICONS.keys())

_KEYWORD_ICONS: list[tuple[tuple[str, ...], str]] = [
    (("钥",), "key"),
    (("药", "瓶", "剂", "针", "血清", "绷带"), "potion"),
    (("斧", "锤", "镐"), "axe"),
    (("刀", "剑", "刃", "匕首", "矛", "镰"), "blade"),
    (("枪", "铳", "炮", "弩", "弓"), "gun"),
    (("杖", "魔杖", "法杖", "权杖"), "staff"),
    (("盾", "护盾", "圆盾"), "shield"),
    (("甲", "盔", "袍", "衣", "护胸", "披风"), "armor"),
    (("戒", "指环", "手环", "项链", "坠"), "ring"),
    (("卷", "轴", "书", "笔记", "图谱", "手稿"), "scroll"),
    (("晶", "宝石", "矿", "核心", "石"), "gem"),
    (("靴", "鞋", "护腿"), "boot"),
    (("芯", "终端", "电路", "数据", "硬盘", "模块"), "chip"),
    (("徽", "章", "圣", "符", "十字", "遗物", "护符"), "relic"),
]


def pick_fallback_icon(
    name: str, item_type: str = "gear", key_tag: str | None = None
) -> list[list[int]]:
    if item_type == "key" or key_tag:
        key = "key"
    elif item_type == "consumable":
        key = "potion"
    else:
        key = "crate"
        for keywords, icon_key in _KEYWORD_ICONS:
            if any(kw in name for kw in keywords):
                key = icon_key
                break
    return [list(row) for row in _FALLBACK_ICONS[key]]


def sanitize_icon(
    raw: Any,
    name: str = "",
    item_type: str = "gear",
    key_tag: str | None = None,
    icon_type: str | None = None,
) -> list[list[int]]:
    """优先使用 icon_type 查本地像素图标库；同时兼容旧版 64 字符字符串 / 8 行字符串 / 8×8 索引矩阵"""
    if isinstance(icon_type, str):
        norm_type = icon_type.strip().lower()
        if norm_type in _FALLBACK_ICONS:
            return [list(row) for row in _FALLBACK_ICONS[norm_type]]
    if isinstance(raw, str):
        norm_raw = raw.strip().lower()
        if norm_raw in _FALLBACK_ICONS:
            return [list(row) for row in _FALLBACK_ICONS[norm_raw]]
        raw = [raw]
    if isinstance(raw, list) and raw and all(isinstance(r, str) for r in raw):
        digits = [int(c) if c.isdigit() else 0 for c in "".join(raw) if not c.isspace()]
        digits = (digits + [0] * ICON_SIZE * ICON_SIZE)[: ICON_SIZE * ICON_SIZE]
        raw = [digits[i * ICON_SIZE : (i + 1) * ICON_SIZE] for i in range(ICON_SIZE)]
    if isinstance(raw, list) and raw and all(isinstance(r, list) for r in raw):
        rows: list[list[int]] = []
        for row in raw[:ICON_SIZE]:
            cleaned: list[int] = []
            for v in row[:ICON_SIZE]:
                try:
                    cleaned.append(max(0, min(ICON_PALETTE_MAX, int(v))))
                except (TypeError, ValueError):
                    cleaned.append(0)
            rows.append(cleaned + [0] * (ICON_SIZE - len(cleaned)))
        while len(rows) < ICON_SIZE:
            rows.append([0] * ICON_SIZE)
        if sum(1 for row in rows for v in row if v) >= 4:
            return rows
    return pick_fallback_icon(name, item_type=item_type, key_tag=key_tag)