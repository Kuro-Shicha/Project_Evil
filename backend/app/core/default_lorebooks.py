from __future__ import annotations

import logging
from typing import Any

from app.core.rag import ingest_lore_document
from app.database.store import GameStore

logger = logging.getLogger(__name__)

DEFAULT_LOREBOOKS: dict[str, list[dict[str, str]]] = {
    "dark_forest": [
        {
            "doc_name": "迷雾荒野编年史.md",
            "visibility": "public",
            "content": (
                "# 灰雾与腐化起源\n"
                "三百年前，边陲圣殿骑士团在迷雾荒野修筑了三座白石哨塔以镇压地底裂隙。随着圣物徽章失窃，灰雾从北境山洞渗出，侵蚀了古树根系与荒废墓园。\n\n"
                "# 边陲地标与行商路线\n"
                "起点酒馆由独眼退役佣兵老汤姆经营，是冒险者补给与打听情报的最后安全区。向北穿过毒藤缠绕的迷雾森林会遭遇洞穴哥布林伏击；向东经由荒废墓园与古桥营地则可避开正面封锁，迂回逼近深处祭坛。\n\n"
                "# 常见怪物与弱点\n"
                "洞穴哥布林依赖生锈铁斧与人数优势，但畏惧火光与破甲重击；荒野毒藤分泌麻痹汁液，可用利刃斩断主根或借火把灼烧开路。"
            ),
        },
        {
            "doc_name": "深渊低语暗线.md",
            "visibility": "gm_only",
            "content": (
                "# 哥布林首领的秘密\n"
                "哥布林首领格鲁克并非天生暴虐，它胸前抢夺来的圣物徽章已被地底深渊低语污染，正将周边遗迹的金属器物转化为腐化共鸣体。\n\n"
                "# 区域生成风格指引\n"
                "新生成的暗黑奇幻区域应多出现潮湿石碑、断裂圣殿徽记、灰雾渗漏裂隙、焦黑篝火与锈蚀铁链等意象，让玩家在探索途中逐步拼凑出骑士团覆灭的真相。"
            ),
        },
    ],
    "cyber_ruins": [
        {
            "doc_name": "霓虹废墟档案.md",
            "visibility": "public",
            "content": (
                "# 下城区断电危机\n"
                "巨企「赫利俄斯重工」撤离旧港区后，失控的自动化安保协议封锁了地下中继网络。帮派与拾荒者在积水地铁口和黑市维修站之间交易军用义体与过期抑制剂。\n\n"
                "# 常用战术与装备\n"
                "电磁脉冲与高频振动刃对失控装配线机甲尤为有效；老旧数据终端常隐藏着绕过封锁区的门禁密钥与安保盲区地图。"
            ),
        },
        {
            "doc_name": "黑冰协议机密.md",
            "visibility": "gm_only",
            "content": (
                "# 核心控制室真相\n"
                "旧区核心机房的主控 AI 仍在执行十年前的「焦土清除」指令，所有巡逻机甲与黑冰防火墙均由其统一调度。\n\n"
                "# 区域生成风格指引\n"
                "新生成的赛博废墟节点应突出冷白频闪灯管、积水电缆、全息广告残影、锈蚀货运集装箱与加密门禁终端，避免中世纪或奇幻词汇。"
            ),
        },
    ],
}


def seed_default_lorebooks(store: GameStore, world_id: str, instance_id: str = "") -> int:
    """
    为内置世界观一次性初始化默认世界书（通过 app_settings 标记，避免用户手动删除后在 reset 时复活）。
    返回本次新写入的切片总数。
    """
    docs = DEFAULT_LOREBOOKS.get(world_id)
    if not docs:
        return 0
    seed_key = f"lore_seeded:{world_id}:{instance_id}" if instance_id else f"lore_seeded:{world_id}"
    if store.get_setting(seed_key) == "1":
        return 0
    if store.list_knowledge_chunks(world_id, instance_id=instance_id if instance_id else None):
        store.set_setting(seed_key, "1")
        return 0

    total_chunks = 0
    for doc in docs:
        try:
            res: dict[str, Any] = ingest_lore_document(
                store,
                world_id=world_id,
                doc_name=doc["doc_name"],
                content=doc["content"],
                visibility=doc["visibility"],
                instance_id=instance_id,
            )
            total_chunks += int(res.get("chunk_count") or 0)
        except Exception as exc:
            logger.warning("初始化默认世界书失败 (%s / %s): %s", world_id, doc["doc_name"], exc)
    store.set_setting(seed_key, "1")
    return total_chunks
