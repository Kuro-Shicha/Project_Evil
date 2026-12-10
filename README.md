# Project Evil

一个基于 LangGraph、FastAPI (SSE)、SQLite 和 Vue 3 的 AI-TRPG 沙盒项目。

项目的核心思路是将**自然语言叙事**与**游戏规则状态**拆开处理：大模型负责理解玩家的自由输入并生成剧情，所有掷骰判定、血量计算、节点合法性校验与状态落库都由后端 Python 代码完成，避免长对话下的数值错乱和状态漂移。

---

## 核心机制

### 1. 自由意图映射与规则裁决
玩家在输入框中可以输入任意行动描述，不限定固定选项。LangGraph 的 `plan` 节点会将自然语言映射为 4 类后端动作（`move`、`attack`、`attribute_check`、`rest`），再交由 `GameService` 校验当前节点类型、目标存活状态与邻接关系并写入 SQLite。

### 2. 判定系统与属性设计
- **六维属性**：力量、敏捷、智力、运气、意志、生理耐受。每项基础 30 点，开局自由分配 60 点，创建后通过 Pydantic `frozen=True` 锁定不可永久成长，局内仅受异常状态临时修正。
- **掷骰公式**：`最终点数 = max(0, 1d100 + 节点难度修正 - 额外骰子之和 - 组合修正)`。点数小于等于属性即成功（相等为艰难成功），原骰 `99~100` 强制大失败，原骰 `1~5` 或最终点数小于等于属性一半为大成功。
- **额外骰池与组合规则**：每 5 次移动触发一次运气判定，成功可获得额外骰子（上限 5 颗，满后可替换低面数骰）。全同点（豹子）和三连顺子等特殊组合通过独立规则列表 `COMBO_RULES` 注册，新增组合无需修改主判定逻辑。

### 3. 快照差分与过程透明化
动作执行前后分别读取世界快照，由 `diff_snapshots` 自动比对节点切换、HP/MP、存活状态、额外骰池、异常状态以及 6 维有效属性变化；同时将本次行动触发的掷骰明细统一收集为 `rolls`，通过 SSE 推给前端展示判定过程与属性变化。

### 4. 可插拔世界观剧本与多 LLM 切换
- **世界观剧本**：以 JSON 文件存放在 `backend/data/worlds/`（内置暗黑奇幻与赛博朋克两套 6 节点剧本）。加载或编辑时会执行 Pydantic Schema 校验与 BFS 地图连通性检查，并将剧本背景提示词与游戏目标注入 DM 上下文。
- **主界面管理**：提供人物卡 CRUD、世界观剧本 CRUD（支持在线编辑与导入 JSON）、以及多 LLM 配置管理（支持 OpenAI 兼容接口，切换后下一回合生效，无需重启服务）。

---

## 架构概览

```mermaid
graph TD
    User["Vue 3 前端"] -->|REST CRUD / 动作输入| API["FastAPI + SSE"]
    API --> LG["LangGraph (plan -> execute -> narrate)"]

    subgraph 规则与持久化
        LG --> SVC["GameService"]
        SVC --> DICE["dice.py (1d100 + 额外骰池)"]
        SVC --> DB[("SQLite (game.db)")]
        LG --> DIFF["diff.py (快照差分)"]
    end

    subgraph 配置与剧本
        WORLDS["data/worlds/*.json"] --> SVC
        LLM["llm_configs 表"] --> LG
    end

    DIFF -->|SSE: turn_result| User
    LG -->|SSE: narrative_delta| User
    SVC -->|SSE / GET snapshot| User
```

---

## 技术栈

- **后端**：Python 3.13 (`uv`)、FastAPI、`sse-starlette`、SQLAlchemy 2.0、SQLite、Pydantic v2、LangGraph、`langchain-openai`
- **前端**：Vue 3、TypeScript、Vite 6、Pinia 3、Tailwind CSS v4、`lucide-vue-next`

---

## 目录结构

```text
Project_Evil/
├── docs/
│   ├── design.txt                   # 数值与玩法设计稿
│   └── API.md                       # 后端接口与 SSE 协议文档
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI 入口
│   │   ├── core/
│   │   │   ├── dice.py              # 1d100 与额外骰池判定
│   │   │   ├── models.py            # 属性、实体、节点模型
│   │   │   ├── diff.py              # 快照差分与判定明细提取
│   │   │   └── world_loader.py      # 剧本加载与 BFS 连通性校验
│   │   ├── database/store.py        # SQLAlchemy 表定义与 CRUD
│   │   ├── services/game_services.py
│   │   ├── agent/simple_graph.py    # LangGraph 编排与动态 LLM 加载
│   │   └── api/                     # game.py / chat.py / llm.py
│   └── data/worlds/                 # 世界观剧本 JSON
└── frontend/
    └── src/
        ├── types/game.ts
        ├── api/client.ts
        ├── stores/gameStore.ts
        └── components/
            ├── home/                # 主界面、人物卡/世界观/LLM 管理
            ├── CharacterPanel.vue   # 角色状态与六维属性面板
            ├── NodeMap.vue          # SVG 节点路线图与敌人状态
            ├── RollAndDiffPanel.vue # 判定过程与属性变化展示
            └── NarrativeFeed.vue    # 流式叙事与自由输入区
```

---

## 本地运行

环境要求：Python 3.11+（建议使用 `uv`）、Node.js 20+、任意 OpenAI 兼容的 LLM API Key（可在 `.env` 或前端主界面中配置）。

### 1. 安装依赖

```powershell
uv sync --directory backend
npm.cmd --prefix frontend install
```

### 2. 配置默认模型（可选）

```powershell
Copy-Item backend\.env.example backend\.env
# 按需填写 LLM_API_KEY、LLM_BASE_URL、LLM_MODEL
```

### 3. 启动服务

需要两个终端分别启动后端与前端：

```powershell
# 后端 (http://127.0.0.1:8000)
uv run --directory backend uvicorn app.main:app --reload --port 8000

# 前端 (http://localhost:5173)
npm.cmd --prefix frontend run dev
```

浏览器访问 `http://localhost:5173` 进入主界面。后端接口文档见 [`docs/API.md`](docs/API.md) 或 `http://127.0.0.1:8000/docs`。

---

## 当前进度

已完成：
- [x] `1d100` + 额外骰池 + 特殊组合策略判定引擎
- [x] 不可成长 6 维属性、异常状态修正与 SQLite 持久化
- [x] 自由意图映射与确定性动作执行（移动、自由检定、战斗、城镇休整）
- [x] 前后快照差分与判定过程明细追踪
- [x] JSON 世界观插件加载（Schema + BFS 连通性校验）
- [x] FastAPI + SSE 流式推送与 Vue 3 主界面（人物卡 / 世界观 / LLM CRUD、SVG 节点图）

待开发：
- [ ] 战斗敏捷先攻轮次、敌人反击与战利品掉落
- [ ] 静态世界观 RAG（ChromaDB）与事件驱动的实体关系图（NetworkX）
- [ ] MCP 工具层封装与核心不变量 `pytest` 回归测试

---

## License

MIT
