# Project Evil

一个基于 LangGraph、FastAPI (SSE)、SQLite、Vue 3 和 Phaser 3 的 **8-bit 像素风 AI-TRPG 沙盒项目**。

项目的核心思路是将**自然语言叙事**与**游戏规则状态**彻底解耦：大模型负责意图理解、场景/道具/技能的动态生成与剧情叙事；所有掷骰判定、血量/魔力/补给/压力计算、先攻轮次、结构化事件与城镇整备、多联骨牌背包、技能上限与单事务原子落库均由后端 Python 规则引擎确定性裁决，避免长对话下的数值错乱与状态漂移。

---

## 核心机制

### 1. 有边界多步 Agent、Hybrid RAG 与确定性裁决
- **9 类原子动作**：LangGraph 的 `plan` 节点结合当前节点事件、背包、已习得技能、节点 NPC、短期对话记忆与 Hybrid RAG 检索资料（`rag.py`：BM25 + 向量检索 + 世界书防剧透召回），将玩家自由输入映射为 9 类原子动作（`move`、`attack`、`cast_skill`、`attribute_check`、`rest`、`use_item`、`unlock`、`talk_npc`、`wait`），经 Pydantic 强校验（兼容 `<think>` 思考块与多模态内容块，失败自动修复重试或降级 `wait`）后交由 `GameService` 确定性执行并单事务落库。
- **有边界多步执行与风险确认**：支持单句复合意图（如“先喝药水再攻击”），经 `evaluate` 节点受 `AGENT_MAX_STEPS`（默认 2，上限 3）硬限制，遇低血量或高危战斗/首领节点时自动停在玩家确认卡。
- **全链路追踪与评测**：每回合自动落盘 `agent_traces`（步骤耗时、重试次数、降级原因、RAG 命中），配套 `backend/evals/run_eval.py` 离线评测脚本。

### 2. 判定系统、六维属性与远征资源
- **六维属性**：力量、敏捷、智力、运气、意志、生理耐受。每项基础 30 点，开局自由分配 60 点，创建后通过 Pydantic `frozen=True` 锁定不可永久成长，局内受异常状态与背包道具动态计算有效属性。
- **掷骰公式**：`最终点数 = max(0, 1d100 + 节点难度修正 - 额外骰子之和 - 组合修正)`。点数小于属性为成功，等于属性为艰难成功，原骰 `1~5` 或最终点数小于等于属性一半为大成功，原骰 `96~100` 强制大失败。
- **额外骰池与组合规则**：探索新节点触发运气检定获取额外骰子（上限 5 颗，满后可替换低面数骰），支持全同点（豹子）与三连顺子组合奖励。
- **远征资源与压力崩溃机制**：除 HP / MP 外引入**补给（Supplies）**与**压力（Stress）**，跨节点移动、营地整备、商铺交易与事件取舍均与资源联动；压力满 100 时触发意志检定，成功获得「美德（Virtue）」增益，失败陷入「折磨（Affliction）」减益。

### 3. Roguelike 战斗舞台、技能连携体系与 6 类节点事件
- **意图预告、防御与快捷喝药**：独立 `CombatArena` 战斗舞台与 `DiceRollStage` 掷骰动画；敌人每回合预告下回合意图（`next_intent`）；玩家除力量/敏捷/智力普攻外，可选择**防御姿态**（当回合受击减伤 50% + 回蓝 + 减压）以及每回合 1 次**不耗主行动的快捷喝药**。
- **技能冷却与四定位连携体系**：所有动态技能具备回合冷却（`cooldown`）、等级（营地可强化至 `Lv.2`）与连携定位（`setup` 铺垫挂状态 / `detonate` 引爆连携增伤与返还 MP / `echo` 蓄能回响强化下次技能 / `sustain` 续航减 CD 与状态净化），战斗胜利后提供**技能 3 选 1** 构筑奖励（满 4 个可替换）。
- **6 类 Roguelike 节点与单向 DAG**：地图采用单向推进 DAG，包含**营地/城镇**（休整、补给、平复压力、技能强化）、**事件**（3 选 1 取舍，部分可触发伏击转入战斗）、**战斗**（含终层 Boss）、**商铺**（以补给兑换异形战利品/药剂）与**遗物宝箱**（3 选 1 异形遗物）。
- **多联骨牌背包与 8×8 像素图标**：战利品由 LLM 生成异形 0/1 矩阵轮廓与 64 字符 8×8 像素图标（经后端确定性钳位与兜底），支持塔科夫式网格拖拽、四向 90° 旋转与一键装箱整理。

### 4. 可配置分层地图、世界书管理与多 LLM 热切换
- **可配置分层地图 (`MapGenConfig`)**：支持自定义地图总层数（3~16 层）、每层节点数（1~4 个）、各类节点权重及敌人强度倍率（0.5x~2.0x）；首次踏入节点时由 LLM 懒渲染地名、环境描写与敌人设定；Phaser 3 画布支持 HiDPI 精准命中点击推进。
- **主界面管理**：提供人物卡 CRUD（实时后端衍生 HP/MP 预览与初始技能生成）、世界观剧本与**世界书（Lorebook）**条目 CRUD、DM 叙事风格提示词自定义，以及多 LLM 配置管理与热切换。

---

## 架构概览

```mermaid
graph TD
    User["Vue 3 + Phaser 3 像素风前端"] -->|REST CRUD / 确定性动作 / 自由输入| API["FastAPI + SSE (api/game, chat, llm)"]
    API --> RT["runtime.py (DI 容器: store / service / llm)"]
    API --> LG["LangGraph (plan -> execute -> evaluate -> narrate)"]
    RT --> LG

    subgraph 规则与持久化
        LG --> SVC["GameService (skill / combat / event / inventory)"]
        SVC --> DICE["dice.py (1d100 + 额外骰池)"]
        SVC --> GEN["map_generator / item_generator / skill_generator / node_renderer"]
        SVC --> DB[("SQLite (game.db, WAL + 乐观锁)")]
        LG --> RAG["rag.py (Hybrid RAG: BM25 + Embedding + Lorebook)"]
        LG --> DIFF["diff.py (快照差分)"]
    end

    subgraph 配置与剧本
        WORLDS["data/worlds/*.json"] --> SVC
        LLM["llm_configs & app_settings 表"] --> RT
    end

    DIFF -->|SSE: turn_result| User
    LG -->|SSE: narrative_delta / agent_trace / combat_log| User
    SVC -->|SSE / GET snapshot & history| User
```

---

## 技术栈

- **后端**：Python 3.11+ (`uv`)、FastAPI、`sse-starlette`、SQLAlchemy 2.0、SQLite (WAL)、Pydantic v2、LangGraph、`langchain-openai`、`pytest`
- **前端**：Vue 3、TypeScript、Phaser 3、Vite 6、Pinia 3、Tailwind CSS v4、`lucide-vue-next`、`@fontsource/fusion-pixel-12px-*`

---

## 目录结构

```text
Project_Evil/
├── start.bat / start.ps1            # Windows 一键启动脚本（后端 + 前端）
├── docs/
│   ├── design.txt                   # 数值与玩法设计稿
│   ├── Requirements_doc.txt         # MVP 需求文档
│   └── API.md                       # 后端 REST 与 SSE 接口文档
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI 入口、lifespan、CORS 与可选鉴权
│   │   ├── runtime.py               # 运行时依赖容器（store / service / LLM 工厂 / 种子初始化）
│   │   ├── core/
│   │   │   ├── dice.py              # 1d100 与额外骰池判定
│   │   │   ├── models.py            # 属性、实体、技能、异形道具、地图配置与节点模型
│   │   │   ├── diff.py              # 快照差分与判定明细提取
│   │   │   ├── llm_utils.py         # LLM JSON 输出清理与解析公共工具
│   │   │   ├── event_templates.py   # 结构化遭遇场景与事件文案模板
│   │   │   ├── item_generator.py    # LLM 异形战利品生成与边界钳位
│   │   │   ├── skill_generator.py   # LLM 动态技能生成与兜底模板
│   │   │   ├── pixel_icons.py       # 8×8 像素图标校验与降级模板
│   │   │   ├── map_generator.py     # 可配置分层 DAG 地图骨架生成
│   │   │   ├── node_renderer.py     # 节点懒渲染与本地兜底
│   │   │   ├── rag.py               # Hybrid RAG（BM25 + 向量检索 + 防剧透世界书/记忆召回）
│   │   │   ├── embeddings.py        # 文本嵌入与相似度计算工具
│   │   │   ├── default_lorebooks.py # 内置世界观默认世界书种子数据
│   │   │   └── world_loader.py      # 剧本加载、路径安全校验与 BFS 连通性校验
│   │   ├── database/store.py        # SQLAlchemy 表定义、原子事务、乐观锁与追踪落库
│   │   ├── services/
│   │   │   ├── game_services.py     # GameService 门面、共享规则辅助与世界生命周期
│   │   │   ├── skill_service.py     # 动态技能生成、授予、领悟替换与放弃
│   │   │   ├── combat_service.py    # 统一战斗回合裁决、先攻、多意图敌人 AI 与通关判定
│   │   │   ├── combat_log.py        # 战斗极简日志格式化
│   │   │   ├── event_service.py     # 节点事件、结构化选择、城镇整备、自由检定与 NPC 对话
│   │   │   └── inventory_service.py # 多联骨牌背包、战利品、道具使用、排序与开锁
│   │   ├── agent/
│   │   │   ├── prompts.py           # Planner / Narrator / Suggestion 系统提示词
│   │   │   └── graph.py             # LangGraph 状态机、有边界多步决策与追踪
│   │   └── api/                     # game.py / chat.py / llm.py
│   ├── data/worlds/                 # 世界观剧本 JSON
│   ├── evals/                       # Agent 评测数据集与离线评测脚本
│   └── tests/                       # pytest 单元测试与回归测试
└── frontend/
    └── src/
        ├── types/game.ts            # 前后端对齐的领域类型与标签映射
        ├── utils/
        │   ├── gameFormat.ts        # 属性/血条/状态/差分格式化与默认地图配置
        │   └── inventoryGrid.ts     # 多联骨牌矩阵旋转、连通边与图标框计算
        ├── api/client.ts            # 统一 JSON 请求封装与 SSE 流解析
        ├── stores/gameStore.ts      # Pinia 状态管理（对局、战斗、背包、主界面 CRUD）
        ├── game/WorldScene.ts       # Phaser 3 分层远征地图与浮动视觉特效
        └── components/
            ├── home/                # HomeHub / CharacterManager / WorldManager / MapConfigEditor / LLMManager / PromptManager
            ├── PhaserStage.vue      # Phaser 3 画布容器
            ├── CharacterPanel.vue   # 角色状态、六维属性、技能栏与背包操作坞
            ├── TarkovInventory.vue  # 多联骨牌网格背包（拖拽 / R 键旋转 / 一键整理）
            ├── CombatArena.vue      # 独立战斗舞台
            ├── DiceRollStage.vue    # 掷骰动画与状态变化条
            ├── PendingSkillBanner.vue # 满技能栏时的领悟替换提示条
            ├── SkillRewardModal.vue # 战斗胜利后技能 3 选 1 奖励弹窗
            ├── PixelIcon.vue        # 8×8 像素图标 SVG 渲染器
            ├── LootModal.vue        # 战利品自动排布与属性对比弹窗
            ├── SettlementModal.vue  # 阵亡 / 通关胜利结算弹窗
            ├── RollAndDiffPanel.vue # 判定过程与属性变化展示
            └── NarrativeFeed.vue    # 事件卡片、城镇整备、流式叙事与自由输入区
```

---

## 本地运行

环境要求：Python 3.11+（建议使用 `uv`）、Node.js 20+、任意 OpenAI 兼容的 LLM API Key（可在 `backend/.env` 或前端主界面中配置）。

### 1. 安装依赖

```powershell
uv sync --directory backend
npm.cmd --prefix frontend install
```

### 2. 配置环境变量（可选）

```powershell
Copy-Item backend\.env.example backend\.env
# 按需填写 LLM_API_KEY、LLM_BASE_URL、LLM_MODEL、GAME_DB_PATH、CORS_ORIGINS、AGENT_MAX_STEPS 等
```

### 3. 启动服务与运行测试

Windows 可直接双击或运行根目录的 `start.bat` / `start.ps1` 一键拉起前后端，也可分终端手动启动：

```powershell
# 后端 (http://127.0.0.1:8000)
uv run --directory backend uvicorn app.main:app --reload --port 8000

# 前端 (http://localhost:5173)
npm.cmd --prefix frontend run dev

# 运行后端单元测试
backend\.venv\Scripts\python.exe -m pytest backend\tests -q

# 运行前端类型检查与生产构建
npm.cmd --prefix frontend run build
```

浏览器访问 `http://localhost:5173` 进入主界面。完整接口文档见 [`docs/API.md`](docs/API.md) 或 `http://127.0.0.1:8000/docs`。

---

## 当前进度

已完成：
- [x] `1d100` + 额外骰池 + 特殊组合策略判定引擎
- [x] 不可成长 6 维属性、异常状态衰减、补给/压力资源与 SQLite 原子事务/乐观锁持久化
- [x] 9 类确定性原子动作（含动态 MP 技能）与有边界多步 Agent 编排（含高危确认卡与 Hybrid RAG）
- [x] Roguelike 战斗舞台：敏捷先攻、敌人意图预告、防御姿态、1 次/回合快捷喝药、技能冷却与四定位连携（铺垫/引爆/回响/续航）、战斗后技能 3 选 1 与 Boss 通关结算
- [x] 单向 DAG 6 类节点（营地/事件/战斗/商铺/遗物宝箱/Boss）、事件伏击切入战斗、压力 100 美德/折磨检定与可配置分层地图
- [x] 多联骨牌异形网格背包、8×8 像素图标生成与渲染、Phaser HiDPI 精准交互与 8-bit 像素风前端 UI
- [x] 剧情对话持久化（F5 刷新不丢档）、世界书管理、自定义 DM 叙事提示词、多 LLM 配置热切换与推理模型输出兼容
- [x] 后端 `pytest` 回归测试（61 用例）与 Agent 离线评测框架

待开发：
- [ ] API Key 静态加密存储与多用户会话隔离
- [ ] 更丰富的事件驱动实体关系图与跨局元进度

---

## License

MIT
