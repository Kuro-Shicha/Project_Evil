# 🎲 AI-TRPG Sandbox

> **由 LLM 驱动叙事、由确定性系统控制世界状态的交互式 Agent 沙盒引擎。**

一个基于 **LangGraph + MCP + SQLite + 分层混合记忆 + Vue 3** 构建的全栈 AI Agent 应用。通过将“非确定性的自然语言叙事”与“确定性的规则裁决及状态存储”彻底解耦，解决长程交互中常见的**设定遗忘、数值幻觉与状态不一致**问题。

---

## ✨ 核心设计原则

> **铁律：AI 负责理解意图与编写剧情，代码负责记账、掷骰与裁决。**

1. **权威状态与叙事分离（Single Source of Truth）**
   - 血量、背包、地图坐标、战争迷雾、NPC 生死等硬状态统一存储在 **SQLite**（唯一可信源）。
   - 所有状态变更必须通过 **GameWorld-MCP** 调用纯 Python 业务层执行数据库事务，并产出带单调递增版本号（`version`）的结构化 `Event`。LLM 仅能基于真实执行结果生成剧情，彻底杜绝“口嗨改数值”或“死人复活”。
2. **分层混合记忆架构（Layered Hybrid Memory）**
   - **硬状态（SQLite）**：精确存储角色属性、物品归属、地图迷雾与事件日志。
   - **静态设定（Chroma RAG，规划中）**：索引世界观背景、规则书与地点描述。
   - **动态关系网（NetworkX，规划中）**：仅由规则引擎产出的确定性 `Event` 驱动更新实体三元组（如 `玩家 --[击杀]--> 哥布林守卫`），禁止依赖 LLM 从剧情文本反向抽取硬状态。
3. **人机协同与断点恢复（Human-in-the-Loop）**
   - 基于 **LangGraph `interrupt` + `AsyncSqliteSaver`** 实现状态机 Checkpoint 持久化。攻击、开锁等高危动作自动挂起并推送确认卡片，玩家确认后再恢复执行 MCP 工具。
4. **事件驱动的 SSE 实时联动**
   - 后端先完成 SQLite 事务落库，再通过 SSE 推送带 `version` 的 `state_event` 与流式 `narrative_delta`；页面刷新（F5）时直接拉取 `GET /api/game/snapshot` 恢复状态。

---

## 🏗️ 系统架构

```mermaid
graph TD
    User["玩家 / Vue 3 前端"] -->|动作指令 & 确认信号| API["FastAPI + SSE"]
    API -->|驱动状态机| LG["LangGraph 状态编排层"]

    subgraph 分层记忆与状态
        LG -->|读取权威状态| DB[("SQLite 数据库")]
        LG -.->|检索静态设定| RAG[("Chroma 向量库 (阶段 3)")]
        LG -.->|查询实体关系| KG[("NetworkX 关系图 (阶段 3)")]
    end

    subgraph 工具协议层
        LG -->|高危动作 Interrupt| Confirm["人工确认卡片 (SqliteSaver)"]
        Confirm -->|确认后恢复| MCP["GameWorld-MCP Server"]
        MCP -->|调用确定性业务| Services["Rule / Map / Inventory Services"]
    end

    Services -->|事务落库 + 产出带 version 的 Event| DB
    Services -.->|事件驱动更新三元组| KG
    Services -->|SSE 推送 state_event| User
    LG -->|基于真实结果流式叙事| User
```

---

## 🛠️ 技术栈

| 模块 | 技术选型 | 说明 |
| :--- | :--- | :--- |
| **后端框架** | FastAPI + `sse-starlette` | 异步接口、快照恢复与 SSE 流式事件推送 |
| **Agent 编排** | LangGraph + `langgraph-checkpoint-sqlite` | 状态机流转、高危动作 `interrupt` 与 Checkpoint 持久化 |
| **工具协议** | Python MCP SDK (`FastMCP`) + `langchain-mcp-adapters` | 统一封装单 `GameWorld-MCP` Server |
| **数据与记忆** | SQLite (`SQLAlchemy` + `aiosqlite`) / ChromaDB / NetworkX | 单一可信硬状态 + 静态 RAG + 事件驱动动态图谱 |
| **前端界面** | Vue 3 + TypeScript + Vite + Pinia + Tailwind CSS v4 | 轻量 CSS Grid 10×10 地图、流式叙事与确认卡片（待开发） |

---

## 🗺️ 分阶段开发进度

- [x] **阶段 1：最小游戏闭环（已完成）**
  - `backend/` 独立脚手架（`uv` + Python 3.13）
  - SQLite 表模型（`WorldState`、`Room`、`Entity`、`GameEvent`）与种子场景（1 房间、1 玩家、1 哥布林守卫）
  - 确定性规则引擎 `RuleService`（d20 命中检定 + 1d6 伤害计算 + 死亡校验 + 版本化事件）
  - 统一 `GameWorld-MCP` Server（`get_world_state`、`attack_target`）
  - LangGraph 状态机（`interrupt` 高危确认 + `AsyncSqliteSaver` + 流式叙事 + 离线降级兜底）
  - FastAPI 接口（`/api/game/snapshot`、`/api/game/reset`、`/api/chat/action`、`/api/chat/resume`）与终端演示脚本
- [ ] **阶段 2：完整 V1 规则与前端联调**
  - 扩展至 2–3 房间、2–3 NPC、10×10 网格移动与战争迷雾（`MapService`）
  - 背包系统、钥匙校验与开锁高危动作（`InventoryService`）、对话动作
  - Vue 3 + Pinia + Tailwind CSS v4 前端三栏界面与 SSE 联动
- [ ] **阶段 3：分层记忆集成**
  - ChromaDB 静态世界观 RAG（`lore_docs/` + `static_rag.py`）
  - NetworkX 事件驱动实体关系图（`entity_graph.py`）

---

## 🚀 快速启动（当前阶段 1）

### 环境要求

- Python 3.11+（本项目使用 Python 3.13 + `uv`）
- （可选）OpenAI 兼容的大模型 API Key（OpenAI / DeepSeek / 通义千问等）；未配置或使用 `--mock` 时自动启用离线确定性叙事器

### 1. 安装依赖

```powershell
uv sync --directory backend
```

### 2. 配置环境变量（可选，接入真实 LLM）

```powershell
Copy-Item backend\.env.example backend\.env
# 编辑 backend\.env，填入 LLM_API_KEY、LLM_BASE_URL、LLM_MODEL
```

### 3. 终端体验最小闭环

```powershell
# 离线模式交互体验（支持观察、攻击挂起确认、掷骰裁决）
uv run --directory backend python scripts/cli_demo.py --mock

# 自动化非交互演示
uv run --directory backend python scripts/cli_demo.py --auto --mock
```

### 4. 启动 FastAPI 后端服务

```powershell
uv run --directory backend uvicorn app.main:app --reload --port 8000
```

启动后可访问 `http://127.0.0.1:8000/docs` 查看交互式 API 文档，或通过以下接口调试：
- `GET /api/game/snapshot`：获取 SQLite 权威世界快照
- `POST /api/game/reset`：重置世界状态与 Checkpoint
- `POST /api/chat/action`：提交动作并返回 SSE 事件流（高危动作返回 `action_confirm` 卡片）
- `POST /api/chat/resume`：确认/取消挂起的高危动作并从 Checkpoint 恢复

---

## ✅ 核心不变量与验收测试

项目通过自动化回归测试（[`backend/tests/test_invariants.py`](backend/tests/test_invariants.py)）持续验证核心架构约束：

- [x] **死人不能复活**：NPC 血量归零后，再次攻击/交互请求会被规则引擎拦截，状态保持死亡。
- [ ] **无钥匙不开锁**：背包缺失对应钥匙时，规则引擎拒绝执行开锁动作（阶段 2）。
- [x] **裁决权归属代码**：命中与伤害完全由后端掷骰与公式决定，免疫提示词注入。
- [x] **刷新不丢档**：`GET /api/game/snapshot` 与 SSE 最终状态完全一致。
- [x] **中断可恢复**：高危动作触发 `interrupt` 挂起后，确认/取消指令均可从 SQLite Checkpoint 正常续跑。
- [x] **叙事不篡改状态**：安全观察动作与取消动作不会修改 SQLite 中的任何硬状态。

运行测试：

```powershell
uv run --directory backend pytest -v
```

---

## 📊 长程一致性评测（规划中）

在 50 轮连续模拟交互下，对比不同架构的稳定性表现（V1 完成后填入实测数据）：

| 评测指标 | Naive Prompt | 纯向量 RAG | 本架构（分层记忆 + MCP） |
| :--- | :---: | :---: | :---: |
| 非法数值修改 / 规则违背率 | TBD | TBD | 0%（架构不变量保证） |
| 世界观与 NPC 设定冲突率 | TBD | TBD | TBD |
| 单轮平均上下文 Token 消耗 | TBD | TBD | TBD |
| 端到端首字响应延迟 (TTFT) | TBD | TBD | TBD |

---

## 📄 License

MIT License
