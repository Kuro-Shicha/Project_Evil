# AI-TRPG Sandbox 后端接口文档 (V1)

- **Base URL**: `http://127.0.0.1:8000`
- **交互式 Swagger 文档**: `http://127.0.0.1:8000/docs`
- **数据格式**: 请求与普通接口响应均为 `application/json`；动作提交接口为 `text/event-stream` (SSE)
- **CORS**: 开发环境已允许任意来源跨域

---

## 1. 健康检查

### `GET /health`

检查后端服务是否正常运行。

**响应示例 (`200 OK`)**
```json
{
  "status": "ok"
}
```

---

## 2. 游戏状态接口 (`/api/game`)

### 2.1 获取权威世界快照

`GET /api/game/snapshot`

页面首次加载或浏览器刷新（F5）时直接调用，用于从 SQLite 恢复完整前端状态。

**响应示例 (`200 OK`)**
```json
{
  "world": {
    "version": 1,
    "action_count": 1,
    "current_node_id": "node_2"
  },
  "current_node": {
    "node_id": "node_2",
    "node_name": "迷雾森林",
    "node_type": "event",
    "description": "浓雾笼罩着古树，一片带刺的暗色毒藤封住了前方小径...",
    "difficulty": 5,
    "neighbor_nodes": ["node_1", "node_3"],
    "enemy_ids": [],
    "visited": true
  },
  "neighbors": [
    { "node_id": "node_1", "node_name": "起点酒馆", "node_type": "town" },
    { "node_id": "node_3", "node_name": "阴暗山洞", "node_type": "combat" }
  ],
  "node_enemies": [],
  "player": {
    "entity_id": "player_1",
    "name": "测试玩家",
    "is_player": true,
    "attributes": {
      "strength": 50,
      "dexterity": 45,
      "intelligence": 40,
      "fortune": 40,
      "will": 35,
      "tolerance": 30
    },
    "effective_attributes": {
      "strength": 50,
      "dexterity": 45,
      "intelligence": 40,
      "fortune": 40,
      "will": 35,
      "tolerance": 30
    },
    "hp": 100,
    "max_hp": 100,
    "mp": 50,
    "max_mp": 50,
    "is_alive": true,
    "extra_dice": [],
    "status_effects": []
  }
}
```

> **字段说明**：
> - `player.attributes`：开局锁定的不可成长基础属性。
> - `player.effective_attributes`：叠加 `status_effects` 修正后的当前有效属性（前端展示属性变化与判定阈值时应以此为准）。
> - `node_enemies`：当前节点绑定的敌人完整列表（与 `player` 字段结构一致，仅 `combat` 节点非空）。

---

### 2.2 重置游戏世界

`POST /api/game/reset`

清空 SQLite 数据并重新初始化 Demo 世界。

**请求体**：无

**响应示例 (`200 OK`)**
```json
{
  "status": "reset",
  "snapshot": { "...同 GET /api/game/snapshot..." }
}
```

---

### 2.3 查询历史事件日志

`GET /api/game/events?limit=50`

按 `version` 升序返回确定性规则引擎产生的历史事件记录。

**Query 参数**
| 参数 | 类型 | 默认值 | 说明 |
| :--- | :--- | :---: | :--- |
| `limit` | `int` | `50` | 最多返回的事件条数 |

**响应示例 (`200 OK`)**
```json
{
  "events": [
    {
      "id": 1,
      "version": 1,
      "event_type": "move",
      "payload": {
        "from": "node_1",
        "to": "node_2",
        "to_type": "event",
        "action_count": 1
      }
    }
  ]
}
```

---

## 3. 玩家动作与流式叙事 (`/api/chat`)

### 3.1 提交玩家自由动作（SSE）

`POST /api/chat/action`

提交玩家的任意自然语言输入，后端经 LangGraph（意图映射 → 确定性规则裁决 & 快照差分 → 流式 DM 叙事）后，通过 **Server-Sent Events (SSE)** 实时推送以下 5 类事件。

**请求体 (`application/json`)**
```json
{
  "user_input": "我用火把烧掉毒藤"
}
```

| 字段 | 类型 | 必填 | 说明 |
| :--- | :--- | :---: | :--- |
| `user_input` | `string` | 是 | 玩家自由输入的动作文本（长度 >= 1） |

---

### SSE 事件流协议（按推送顺序）

#### 1) `event: turn_result` — 判定过程与属性变化
在确定性规则引擎落库后**第一时间推送**，前端可用于立即渲染 **🎲 掷骰过程卡片** 和 **📊 属性/血量变化浮标**。

```json
{
  "action": {
    "type": "attribute_check",
    "attr_name": "intelligence",
    "risk_level": "high",
    "intent_summary": "用火把烧掉毒藤"
  },
  "rolls": [
    {
      "attr_name": "intelligence",
      "attr_value": 40,
      "difficulty": 5,
      "base_roll": 95,
      "extra_dice": [6, 6],
      "extra_rolls": [3, 3],
      "combos": [{ "name": "all_same", "bonus": 2 }],
      "combo_bonus": 2,
      "final_value": 92,
      "outcome": "critical_failure"
    }
  ],
  "state_changes": [
    {
      "scope": "entity",
      "entity_id": "player_1",
      "entity_name": "测试玩家",
      "field": "hp",
      "before": 100,
      "after": 75,
      "delta": -25
    },
    {
      "scope": "entity",
      "entity_id": "player_1",
      "entity_name": "测试玩家",
      "field": "status_effects",
      "before": [],
      "after": ["轻伤"]
    },
    {
      "scope": "attribute",
      "entity_id": "player_1",
      "entity_name": "测试玩家",
      "field": "intelligence",
      "before": 40,
      "after": 30,
      "delta": -10
    }
  ],
  "result": { "...原始动作返回值；若动作被规则拦截，则包含 error 字段..." }
}
```

> 若动作被规则引擎拦截（如非战斗节点喊攻击、目标已死亡、节点不相邻），`rolls` 与 `state_changes` 均为空数组 `[]`，`result` 为 `{"error": "具体拦截原因"}`。

#### 2) `event: narrative_delta` — 流式 DM 叙事片段（多次触发）
逐 token 推送，前端拼接到当前回合的消息气泡中即可实现打字机效果。

```json
{
  "delta": "浓雾像湿冷的裹尸布贴上来，"
}
```

#### 3) `event: snapshot` — 本回合最新权威快照
叙事结束后推送完整快照（结构同 `GET /api/game/snapshot`），前端可直接覆写 Pinia Store 保证零偏差。

#### 4) `event: done` — 本回合结束标志
```json
{
  "status": "completed",
  "version": 2
}
```

#### 5) `event: error` — 服务异常（仅出错时推送）
```json
{
  "message": "具体错误信息"
}
```

---

## 4. 字段枚举速查表

### 4.1 节点类型 (`node_type`)
| 值 | 中文含义 |
| :--- | :--- |
| `town` | 城镇节点（安全区，支持休整） |
| `event` | 事件节点（开放式困境，支持自由创意检定） |
| `combat` | 战斗节点（绑定敌人，支持多属性攻击） |

### 4.2 判定结果 (`outcome`)
| 值 | 中文含义 | 规则条件 |
| :--- | :--- | :--- |
| `critical_success` | 大成功 | 原骰 `1~5` 或 `最终点数 <= 属性 // 2` |
| `success` | 成功 | `最终点数 < 属性` |
| `hard_success` | 艰难成功 | `最终点数 == 属性` |
| `failure` | 失败 | `最终点数 > 属性` |
| `critical_failure` | 大失败 | 原骰 `99~100`（强制）或 `最终点数 >= 属性 * 2` |

### 4.3 六维属性 (`attr_name`)
`strength`（力量） / `dexterity`（敏捷） / `intelligence`（智力） / `fortune`（运气） / `will`（意志） / `tolerance`（生理耐受）

### 4.4 状态变化作用域 (`state_changes[].scope`)
| `scope` | `field` 示例 | 说明 |
| :--- | :--- | :--- |
| `world` | `current_node` | 玩家所在节点切换 |
| `entity` | `hp`, `mp`, `is_alive`, `extra_dice`, `status_effects` | 实体生存与状态变化 |
| `attribute` | `strength`, `intelligence`, ... | 6 维有效属性变化（由异常状态或装备引起） |
