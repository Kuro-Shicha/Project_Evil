# AI-TRPG Sandbox 后端接口文档 (V2)

- **Base URL**: `http://127.0.0.1:8000`
- **交互式 Swagger 文档**: `http://127.0.0.1:8000/docs`
- **数据格式**: 普通接口均为 `application/json`；自由动作流接口为 `text/event-stream` (SSE)
- **鉴权（可选）**: 当后端配置 `API_AUTH_TOKEN` 环境变量时，除 `/health` 外所有请求需携带 `Authorization: Bearer <token>` 或 `X-API-Key: <token>`
- **错误码约定**: 领域规则校验失败返回 `400 Bad Request`；资源不存在返回 `404 Not Found`；乐观锁并发冲突返回 `409 Conflict`

---

## 1. 健康检查

### `GET /health`
检查后端服务状态。响应：`{"status": "ok"}`。

---

## 2. 对局生命周期与诊断 (`/api/game`)

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/api/game/snapshot` | 获取 SQLite 权威世界快照（页面初始化与 F5 刷新恢复） |
| `POST` | `/api/game/new` | 按选定剧本、人物卡（或自定义 60 点分配）及 `map_config` 开启新局 |
| `POST` | `/api/game/reset` | 保留当前剧本、角色姓名、属性分配、初始技能与地图参数快速重开一局 |
| `GET` | `/api/game/history?limit=200` | 读取持久化剧情日志（`narrative_logs`），用于 F5 刷新恢复对话框 |
| `GET` | `/api/game/events?limit=50` | 按 `version` 升序返回确定性规则引擎事件日志 |
| `GET` | `/api/game/traces?limit=30` | 查询最近的 Agent 执行追踪记录（耗时、步骤、重试、降级、RAG 命中） |
| `GET` | `/api/game/traces/{trace_id}` | 查询单条 Agent 执行追踪详情 |
| `GET` | `/api/game/rag/search?q=...&top_k=4` | 对当前世界观、世界书、节点、NPC 与近期历史执行 Hybrid RAG 检索 |
| `GET` | `/api/game/items/catalog?world_id=...` | 查看 LLM 生成并持久化的道具图鉴 |

### `POST /api/game/new` 请求体示例
```json
{
  "world_id": "dark_forest",
  "character_id": "char_default_allen",
  "use_random_map": true,
  "map_config": {
    "num_layers": 9,
    "min_nodes_per_layer": 2,
    "max_nodes_per_layer": 4,
    "enemy_strength": 1.0,
    "node_weights": { "town": 0.15, "event": 0.42, "combat": 0.43 }
  }
}
```

### `GET /api/game/snapshot` 核心字段说明
- `world`: `{ version, action_count, current_node_id }`
- `world_meta`: 当前剧本元信息（`world_id`, `title`, `genre`, `goal`, `map_config`, `game_status`）
- `game_status`: `"playing" | "victory" | "defeat"`
- `current_node`: 当前节点详情（含 `node_type`, `layer`, `difficulty`, `active_event`, `event_resolved`, `town_services_used`, `town_services_limit`, `shop_items`, `treasure_options`, `is_boss_node` 等）
- `neighbors` / `all_nodes`: 相邻推进节点与全图 DAG 节点摘要（含 `can_move` / `move_lock_reason`）
- `node_enemies` / `node_npcs`: 当前节点绑定的敌人（含 `next_intent` 下回合意图预告）与 NPC 列表
- `player`: 玩家实体（`attributes`, `effective_attributes`, `hp`, `max_hp`, `mp`, `max_mp`, `supplies`, `max_supplies`, `stress`, `max_stress`, `is_alive`, `extra_dice`, `status_effects`, `skills`（含 `synergy_role`, `cooldown`, `cooldown_remaining`, `level`）, `pending_skills`, `pending_skill_choices`, `quick_potion_used`, `inventory`）

---

## 3. 人物卡与世界观剧本 CRUD (`/api/game`)

### 3.1 人物卡管理
| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `POST` | `/api/game/characters/preview` | 根据 `allocation` 实时计算后端权威衍生数值（`attributes`, `max_hp`, `max_mp`, `remaining_points`） |
| `GET` | `/api/game/characters` | 获取人物卡列表 |
| `POST` | `/api/game/characters` | 新建人物卡（校验 60 点分配并自动生成初始招牌技能） |
| `PUT` | `/api/game/characters/{profile_id}` | 更新人物卡（保留已有初始招牌技能） |
| `DELETE` | `/api/game/characters/{profile_id}` | 删除人物卡 |

### 3.2 世界观剧本与世界书（Lorebook）管理
| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/api/game/worlds` | 获取可用世界观剧本摘要列表 |
| `GET` | `/api/game/worlds/{world_id}` | 获取单个剧本完整 JSON |
| `POST` | `/api/game/worlds/upload` | 上传/新建世界观剧本 JSON（执行路径安全、Schema 与 BFS 连通性校验） |
| `PUT` | `/api/game/worlds/{world_id}` | 更新指定世界观剧本 |
| `DELETE` | `/api/game/worlds/{world_id}` | 删除指定世界观剧本 |
| `GET` | `/api/game/worlds/{world_id}/lore` | 获取指定世界观的世界书（Lorebook）条目列表 |
| `POST` | `/api/game/worlds/{world_id}/lore` | 新增或更新世界书条目（供 Hybrid RAG 检索使用） |
| `DELETE` | `/api/game/worlds/{world_id}/lore` | 删除指定世界书条目 |

---

## 4. 确定性推进、战斗、节点交互与技能操作 (`/api/game`)

以下接口直接调用确定性规则引擎，统一返回 `result`、`rolls`、`state_changes`、日志记录及最新 `snapshot`：

| 方法 | 路径 | 请求体 / 说明 |
| :--- | :--- | :--- |
| `POST` | `/api/game/move` | `{"target_node_id": "..."}` — 单向 DAG 推进至下一层相邻节点（自动校验未清理敌人/未结算事件/待领技能） |
| `POST` | `/api/game/combat/attack` | `{"target_id": "...", "attr_name": "strength\|dexterity\|intelligence"}` — 战斗界面直接发动物理/法术攻击 |
| `POST` | `/api/game/combat/defend` | 无请求体 — 进入防御姿态（本回合受击减伤 50%、恢复 MP、降低压力，并触发敌人回合） |
| `POST` | `/api/game/skill` | `{"skill_id": "...", "target_id": "可选"}` — 释放已习得 MP 技能（含冷却校验与 `setup`/`detonate`/`echo`/`sustain` 连携结算） |
| `POST` | `/api/game/event/choice` | `{"choice_id": "..."}` — 执行事件节点的结构化 3 选 1 方案（部分分支可触发伏击转入战斗） |
| `POST` | `/api/game/town/action` | `{"action_type": "camp_rest\|resupply\|calm_mind\|upgrade_skill\|leave_town", "skill_id": "强化技能时必填"}` — 执行营地有限整备或强化技能至 Lv.2 |
| `POST` | `/api/game/shop/buy` | `{"offer_id": "..."}` — 在商铺节点消耗补给购买商品 |
| `POST` | `/api/game/shop/leave` | 无请求体 — 离开商铺并解除节点推进锁定 |
| `POST` | `/api/game/treasure/pick` | `{"option_id": "..."}` — 在遗物宝箱节点 3 选 1 领取异形遗物 |
| `POST` | `/api/game/skills/reward/pick` | `{"skill_id": "可选，为空表示跳过", "replace_skill_id": "满4个时必填"}` — 战斗胜利后从 3 选 1 技能池中领悟/替换或跳过 |
| `POST` | `/api/game/skills/learn` | `{"skill_id": "...", "replace_skill_id": "满4个时必填"}` — 从 `pending_skills` 习得或替换技能 |
| `DELETE` | `/api/game/skills/pending/{skill_id}` | 放弃单个待领悟技能 |

---

## 5. 多联骨牌背包与战利品 (`/api/game/inventory`)

| 方法 | 路径 | 请求体 / 说明 |
| :--- | :--- | :--- |
| `POST` | `/api/game/inventory/use` | `{"item_id": "..."}` — 使用背包中的消耗品或钥匙道具（战斗中每回合第 1 次喝药为免费快捷动作，不消耗本回合主行动） |
| `POST` | `/api/game/inventory/loot/place` | `{"item_id": "...", "x": 0, "y": 0, "rotated": false, "rotation": 0}` — 将待拾取战利品拖入背包格子 |
| `POST` | `/api/game/inventory/move` | `{"item_id": "...", "x": 0, "y": 0, "rotated": false, "rotation": 0}` — 在背包格子内移动或四向旋转物品 |
| `POST` | `/api/game/inventory/sort` | 一键整理背包（按占格数降序 first-fit 自动装箱） |
| `DELETE` | `/api/game/inventory/items/{item_id}` | 丢弃背包内指定物品 |
| `DELETE` | `/api/game/inventory/loot/{item_id}` | 丢弃单件待拾取战利品 |
| `POST` | `/api/game/inventory/loot/clear` | 放弃剩余全部待拾取战利品 |

---

## 6. 玩家自由动作流与行动灵感 (`/api/chat`)

### 6.1 提交玩家自由动作（SSE）
`POST /api/chat/action`

**请求体**
```json
{
  "user_input": "先喝治疗药水再攻击哥布林",
  "compact_log": false
}
```
- `user_input` (`string`, 必填): 玩家自由输入的动作文本。
- `compact_log` (`boolean`, 默认 `false`): 战斗界面模式；为 `true` 时仍完整流式推送 AI 叙事，但向主对话框仅持久化一行极简战斗摘要并推送 `combat_log` 事件。

**SSE 事件流协议（按推送顺序）**
1. `event: turn_result` — 确定性规则裁决结果、掷骰明细 `rolls`、快照差分 `state_changes`、RAG 命中 `rag_hits`、执行状态 `status` 与降级原因 `fallback_reason`。若动作被规则拦截，`result` 包含 `{"error": "..."}`。
2. `event: narrative_delta` — 流式 DM 叙事文本片段 `{"delta": "..."}`（多次触发）。
3. `event: agent_trace` — 本回合完整的 Agent 执行追踪（步骤明细、耗时统计、`pending_confirmation` 风险确认卡等）。
4. `event: combat_log` — 仅当 `compact_log=true` 时推送，返回持久化后的最简战斗记录对象。
5. `event: snapshot` — 本回合最新权威世界快照（同 `GET /api/game/snapshot`）。
6. `event: done` — 本回合结束标志 `{"status": "completed", "version": 2}`。
7. `event: error` — 服务端异常（仅出错时推送）`{"message": "..."}`。

### 6.2 异步获取行动灵感
`POST /api/chat/suggestions`

在 `done` 事件后由前端异步调用，不阻塞主叙事流。

**请求体**: `{"recent_narrative": "最近一段 DM 叙事文本"}`  
**响应**: `{"suggestions": ["动作建议1", "动作建议2", "动作建议3"]}`

---

## 7. LLM 配置与自定义叙事提示词 (`/api/llm`)

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/api/llm/configs` | 获取所有 LLM 配置（API Key 自动脱敏）及当前激活配置 |
| `POST` | `/api/llm/configs` | 新增 LLM 配置（支持 OpenAI 兼容 `base_url` / `model` / `api_key` / `temperature`） |
| `PUT` | `/api/llm/configs/{config_id}` | 更新配置（`api_key` 留空则保留原值） |
| `POST` | `/api/llm/configs/{config_id}/activate` | 热切换当前激活模型（下一回合立即生效） |
| `DELETE` | `/api/llm/configs/{config_id}` | 删除指定 LLM 配置 |
| `GET` | `/api/llm/narrator-prompt` | 获取当前生效的 DM 叙事提示词、内置默认提示词与 `is_custom` 标记 |
| `PUT` | `/api/llm/narrator-prompt` | `{"prompt": "..."}` — 保存自定义 DM 叙事风格提示词 |
| `POST` | `/api/llm/narrator-prompt/reset` | 恢复内置默认 DM 叙事提示词 |

---

## 8. 字段枚举速查表

### 8.1 节点类型 (`node_type`) 与事件类型 (`event_type`)
| `node_type` | `event_type` | 说明 |
| :--- | :--- | :--- |
| `town` | `rest` | 营地/城镇节点（安全区，支持有限次数休整、补给、平复压力与技能强化） |
| `event` | `encounter` | 事件节点（结构化 3 选 1 困境，部分选项可能触发伏击进入战斗，亦支持自由检定） |
| `combat` | `combat` | 战斗节点（绑定敌人并预告下回合意图，支持普攻、防御、连携技能与快捷喝药） |
| `shop` | `shop` | 商铺节点（消耗补给选购异形装备或药剂） |
| `treasure` | `treasure` | 遗物宝箱节点（3 选 1 获取异形遗物） |

### 8.2 技能连携定位 (`synergy_role`)
| `synergy_role` | 中文标签 | 联动机制 |
| :--- | :--- | :--- |
| `setup` | 铺垫 | 施放后为目标施加破甲/致盲/动摇等异常状态，为引爆技能创造条件 |
| `detonate` | 引爆 | 目标存在异常状态时触发连携：伤害提升（最高 1.65x）并返还部分 MP |
| `echo` | 回响 | 施放后赋予自身 `resonance`（共鸣）蓄能，使下一次技能获得额外威力加成与强化效果 |
| `sustain` | 续航 | 治疗/减压并缩短其他技能 1 回合冷却，维持长线循环 |

### 8.3 判定结果 (`outcome`)
| 值 | 中文含义 | 规则条件 |
| :--- | :--- | :--- |
| `critical_success` | 大成功 | 原骰 `1~5` 或 `最终点数 <= 属性 // 2` |
| `success` | 成功 | `最终点数 < 属性` |
| `hard_success` | 艰难成功 | `最终点数 == 属性` |
| `failure` | 失败 | `最终点数 > 属性` |
| `critical_failure` | 大失败 | 原骰 `96~100`（强制）或 `最终点数 >= 属性 * 2` |

### 8.4 六维属性 (`attr_name`)
`strength`（力量） / `dexterity`（敏捷） / `intelligence`（智力） / `fortune`（运气） / `will`（意志） / `tolerance`（生理耐受）

### 8.5 状态变化作用域 (`state_changes[].scope`)
| `scope` | `field` 示例 | 说明 |
| :--- | :--- | :--- |
| `world` | `current_node` | 玩家所在节点切换 |
| `entity` | `hp`, `mp`, `supplies`, `stress`, `is_alive`, `extra_dice`, `status_effects` | 实体生存、远征资源与状态变化 |
| `attribute` | `strength`, `intelligence`, ... | 6 维有效属性变化（由异常状态或背包装备引起） |
