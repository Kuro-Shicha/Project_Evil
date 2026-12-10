# Project Evil

一个基于 LangGraph、FastAPI (SSE)、SQLite、Vue 3 和 Phaser 3 的 AI-TRPG 沙盒项目。

项目的核心思路是将**自然语言叙事**与**游戏规则状态**拆开处理：大模型负责理解玩家的自由输入并生成剧情，所有掷骰判定、血量/魔力计算、节点合法性校验、背包与开锁规则以及单事务原子落库都由后端 Python 代码完成，避免长对话下的数值错乱和状态漂移。

---

## 核心机制

### 1. 自由意图映射与规则裁决
玩家在输入框中可以输入任意行动描述，不限定固定选项。LangGraph 的 `plan` 节点结合玩家背包、节点 NPC 与最近对话记忆，将自然语言映射为 8 类后端原子动作（`move`、`attack`、`attribute_check`、`rest`、`use_item`、`unlock`、`talk_npc`、`wait`），经 Pydantic 强校验（失败自动修复重试或降级 `wait`）后交由 `GameService` 确定性裁决并单事务原子落库。

### 2. 判定系统与属性设计
- **六维属性**：力量、敏捷、智力、运气、意志、生理耐受。每项基础 30 点，开局自由分配 60 点，创建后通过 Pydantic `frozen=True` 锁定不可永久成长，局内受异常状态与背包道具加成动态计算有效属性。
- **掷骰公式**：`最终点数 = max(0, 1d100 + 节点难度修正 - 额外骰子之和 - 组合修正)`。点数小于属性为成功，等于属性为艰难成功，原骰 `1~5` 或最终点数小于等于属性一半为大成功，原骰 `96~100` 强制大失败。
- **战斗与资源**：攻击仅允许力量/敏捷/智力，其中智力法术攻击消耗 `10 MP` 并享有更高基础威力与耐受穿透；支持敏捷先攻排序、敌人反击、战利品掉落与击败 Boss 通关结算。
- **额外骰池与组合规则**：每首次探索 5 个新节点触发一次运气判定，可获得额外骰子（上限 5 颗，满后可替换低面数骰）。全同点（豹子）和三连顺子通过 `COMBO_RULES` 注册扩展。

### 3. 快照差分、过程透明化与刷新不丢档
- 动作执行前后由 `diff_snapshots` 自动比对节点切换、HP/MP、存活状态、额外骰池、异常状态及 6 维有效属性变化，并将掷骰明细 `rolls` 通过 SSE 实时推给前端。
- 世界状态、背包、事件日志与剧情对话历史（`narrative_logs`）全部持久化至 SQLite，支持乐观锁并发控制与 F5 刷新完整恢复。

### 4. 可插拔世界观剧本与多 LLM 切换
- **世界观剧本**：以 JSON 文件存放在 `backend/data/worlds/`（内置暗黑奇幻与赛博朋克两套 6 节点剧本，含预设敌人与 NPC）。加载/上传时执行 `world_id` 合法性校验、Pydantic Schema 校验与 BFS 地图连通性检查。
- **主界面管理**：提供人物卡 CRUD、世界观剧本 CRUD（支持在线编辑与导入 JSON）、以及多 LLM 配置管理（支持 OpenAI 兼容接口，切换后下一回合生效，无需重启服务）。

---

## 架构概览

```mermaid
graph TD
    User["Vue 3 + Phaser 3 前端"] -->|REST CRUD / 动作输入| API["FastAPI + SSE"]
    API --> LG["LangGraph (plan -> execute -> narrate)"]

    subgraph 规则与持久化
        LG --> SVC["GameService (combat / event / inventory)"]
        SVC --> DICE["dice.py (1d100 + 额外骰池)"]
        SVC --> DB[("SQLite (game.db, WAL + 乐观锁)")]
        LG --> DIFF["diff.py (快照差分)"]
    end

    subgraph 配置与剧本
        WORLDS["data/worlds/*.json"] --> SVC
        LLM["llm_configs 表"] --> LG
    end

    DIFF -->|SSE: turn_result| User
    LG -->|SSE: narrative_delta| User
    SVC -->|SSE / GET snapshot & history| User
```

---

## 技术栈

- **后端**：Python 3.11+ (`uv`)、FastAPI、`sse-starlette`、SQLAlchemy 2.0、SQLite (WAL)、Pydantic v2、LangGraph、`langchain-openai`、`pytest`
- **前端**：Vue 3、TypeScript、Phaser 3、Vite 6、Pinia 3、Tailwind CSS v4、`lucide-vue-next`

---

## 目录结构

```text
Project_Evil/
├── docs/
│   ├── design.txt                   # 数值与玩法设计稿
│   ├── Requirements_doc.txt         # MVP 需求文档
│   └── API.md                       # 后端接口与 SSE 协议文档
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI 入口、lifespan、CORS 与可选鉴权
│   │   ├── core/
│   │   │   ├── dice.py              # 1d100 与额外骰池判定
│   │   │   ├── models.py            # 属性、实体、道具、NPC、节点模型
│   │   │   ├── diff.py              # 快照差分与判定明细提取
│   │   │   ├── item_generator.py    # LLM 战利品生成与边界校验
│   │   │   ├── map_generator.py     # 可选分层随机地图骨架生成
│   │   │   ├── node_renderer.py     # 节点懒渲染与本地兜底模板
│   │   │   └── world_loader.py      # 剧本加载、路径安全校验与 BFS 连通性校验
│   │   ├── database/store.py        # SQLAlchemy 表定义、原子事务与乐观锁
│   │   ├── services/
│   │   │   ├── game_services.py     # GameService 门面与世界生命周期
│   │   │   ├── combat_service.py    # 先攻、物理/法术攻击、反击与通关判定
│   │   │   ├── event_service.py     # 随机事件、自由检定、休整与 NPC 对话
│   │   │   └── inventory_service.py # 二维网格背包、战利品、道具使用与开锁
│   │   ├── agent/simple_graph.py    # LangGraph 编排、记忆注入与容错规划
│   │   └── api/                     # game.py / chat.py / llm.py
│   ├── data/worlds/                 # 世界观剧本 JSON
│   └── tests/                       # pytest 单元测试与回归测试
└── frontend/
    └── src/
        ├── types/game.ts
        ├── api/client.ts
        ├── stores/gameStore.ts
        ├── game/WorldScene.ts       # Phaser 3 交互地图、敌人卡片与特效舞台
        └── components/
            ├── home/                # 主界面、人物卡/世界观/LLM 管理
            ├── PhaserStage.vue      # Phaser 3 画布容器
            ├── CharacterPanel.vue   # 角色状态、六维属性与二维格子背包
            ├── LootModal.vue        # 战利品拾取弹窗
            ├── SettlementModal.vue  # 阵亡 / 通关胜利结算弹窗
            ├── RollAndDiffPanel.vue # 判定过程与属性变化展示
            └── NarrativeFeed.vue    # 流式叙事、持久化历史与自由输入区
```

---

## 本地运行

环境要求：Python 3.11+（建议使用 `uv`）、Node.js 20+、任意 OpenAI 兼容的 LLM API Key（可在 `.env` 或前端主界面中配置）。

### 1. 安装依赖

```powershell
uv sync --directory backend
npm.cmd --prefix frontend install
```

### 2. 配置环境变量（可选）

```powershell
Copy-Item backend\.env.example backend\.env
# 按需填写 LLM_API_KEY、LLM_BASE_URL、LLM_MODEL、GAME_DB_PATH、CORS_ORIGINS 等
```

### 3. 启动服务与运行测试

需要两个终端分别启动后端与前端：

```powershell
# 后端 (http://127.0.0.1:8000)
uv run --directory backend uvicorn app.main:app --reload --port 8000

# 前端 (http://localhost:5173)
npm.cmd --prefix frontend run dev

# 运行后端单元测试
backend\.venv\Scripts\pytest.exe backend\tests -v
```

浏览器访问 `http://localhost:5173` 进入主界面。后端接口文档见 [`docs/API.md`](docs/API.md) 或 `http://127.0.0.1:8000/docs`。

---

## 当前进度

已完成：
- [x] `1d100` + 额外骰池 + 特殊组合策略判定引擎
- [x] 不可成长 6 维属性、异常状态衰减与 SQLite 原子事务/乐观锁持久化
- [x] 8 类确定性原子动作（移动、攻击/法术耗蓝、自由检定、休整、使用道具、钥匙开锁、NPC 对话、等待）
- [x] 战斗敏捷先攻轮次、敌人反击、二维网格背包战利品与 Boss 通关结算
- [x] 剧情对话持久化（F5 刷新不丢剧情）、DM 短期对话记忆与规划容错降级
- [x] JSON 世界观插件加载（路径安全 + Schema + BFS 连通性校验）
- [x] FastAPI + SSE 流式推送与 Vue 3 + Phaser 3 交互前端
- [x] 核心规则、安全性与并发控制 `pytest` 回归测试

待开发：
- [ ] 静态世界观 RAG（ChromaDB）与事件驱动的实体关系图（NetworkX）
- [ ] API Key 静态加密存储与多用户会话隔离

---

## License

MIT
