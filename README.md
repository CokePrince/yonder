# Yonder

一个开源的 **AI 自动化定性用户访谈平台**，支持实时文字与语音对谈、可交互访谈组件、结构化证据整理、多格式实录导出与主题级 AI 分析报告。

![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-blue)
![Node.js 22+](https://img.shields.io/badge/Node.js-22%2B-green)
![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688)
![LiveKit](https://img.shields.io/badge/Voice-LiveKit%20%2B%20Bailian-orange)
![License](https://img.shields.io/badge/License-AGPL--3.0-blue)

---

## 核心功能

- **实时文字 / 语音 AI 主持**：支持多轮语义对话与原生 Tool Calling，实时下发交互组件、管理会话流程与自然收束。
- **可选实时语音链路**：接入 LiveKit 与阿里云百炼实时 ASR（支持自定义热词）和流式 TTS，浏览器复用单一麦克风采集流。
- **多模态图片输入**：支持在访谈中展示参考图或接收受访者上传的标注图片，直传多模态视觉模型。
- **交互式访谈组件**：内置多种可跳过的结构化交互组件，支持动态标题、口述/文字代操作提交与结构化回执。
- **可替换领域知识架构**：仅开源领域知识检索客户端（`RetrievalClient`，别名优先 + BM25）、格式校验工具与空包接口；不含任何预置业务知识内容，支持按需挂载自有知识包或以通用无知识包模式运行。
- **研究者工作台与报告导出**：提供受访者编号派发、断点续访、单场确定性实录导出（JSON / 离线 HTML / Markdown / PDF / Word）以及按主题聚合的 AI 分析报告与图表。

---

## 仓库结构（Monorepo）

```text
yonder/
├── 01_local_policy/            # LLM 局部对话策略与原生工具调用包
├── 02_interview_platform/      # 平台层：FastAPI 后端、受访者端、研究者管理端、语音 worker
│   ├── backend/                # 会话生命周期、L0 事件账本、组件执行、报告导出
│   ├── frontend/               # 受访者访谈端（/start）与调试端（/research）
│   ├── admin-frontend/         # 研究者管理工作台（/）
│   ├── packages/               # 共享 UI 组件包（participant-ui / studio-ui）
│   ├── voice/                  # LiveKit 实时语音 worker
│   ├── schemas/                # 运行时数据 Schema
│   └── tests/                  # 平台后端测试
├── 03_domain_knowledge/        # 领域知识包框架（仅开源检索客户端、校验工具与接口，不含预置内容）
├── 04_interview_intelligence/  # 上下文装配、证据账本、后台规划与异步调度模块
└── shared/                     # 跨模块契约文件（runtime.v0.1.json）与 API 密钥模板
```

> 说明：本开源仓库聚焦于核心访谈平台与插件架构，不包含商业化运营后台、支付计费模块、私有部署脚本及预置行业知识库内容。

---

## 架构概览

系统采用同进程模块化单体结构：

```mermaid
flowchart LR
    U[受访者端 /start] <-->|文字 / 语音 / 组件| P[02 Interview Platform<br/>FastAPI + L0 事件账本]
    A[研究者管理端 /] <--> P
    P -->|1. 提交事件| C[04/05 Context & Evidence<br/>上下文装配 / 证据账本]
    C -->|2. buildLocalContext| L[01 Local Policy<br/>LLM 对话与 Tool Call]
    L -->|3. 回复与工具提议| P
    P -.->|异步调度| G[04 Global Planner<br/>低频导航]
    K[03 Domain Knowledge<br/>自有知识包插件（可选）] -.-> C
    K -.-> G
    P <-->|可选语音| V[LiveKit + ASR/TTS]
```

---

## 快速开始

### 环境要求

- Python **3.12+**
- Node.js **22+**
- （可选）`ffprobe`（媒体时长与编码校验）
- （可选）LiveKit 服务（仅实时语音模式需要）

### 1. 安装依赖

```powershell
# 进入平台目录安装后端依赖
cd 02_interview_platform
python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r requirements.txt -r requirements-local-policy.txt

# （可选）安装领域知识检索框架
./.venv/Scripts/python.exe -m pip install -e ../03_domain_knowledge

# 安装并构建前端 workspaces
npm install
npm run build
```

### 2. 配置环境变量

复制模板并填入你自己的密钥（**请勿提交真实 `.env` 文件**）：

- `shared/api-keys.env.example` → `shared/api-keys.env`
- `01_local_policy/.env.example` → `01_local_policy/.env`

| 变量名 | 说明 | 是否必需 |
|---|---|---|
| `LLM_API_KEY` / `DEEPSEEK_API_KEY` | LLM API Key（兼容 OpenAI Chat Completions 接口） | 真实模型模式必需 |
| `LLM_BASE_URL` | LLM 接口地址 | 真实模型模式可选 |
| `LLM_MODEL` | LLM 模型名称 | 真实模型模式可选 |
| `DASHSCOPE_API_KEY` | 阿里云百炼密钥（实时 ASR / TTS） | 语音模式必需 |
| `LIVEKIT_API_KEY` / `LIVEKIT_API_SECRET` | LiveKit 服务端密钥 | 语音模式必需 |

### 3. 启动本地服务

```powershell
cd 02_interview_platform

# 启动后端 API（默认 http://127.0.0.1:8000；去掉 -RealModel 使用离线 Mock）
./scripts/start-local.ps1 -Service api -RealModel

# 启动受访者访谈端（http://127.0.0.1:5173/start）
./scripts/start-local.ps1 -Service web

# 启动研究者管理端（http://127.0.0.1:5186/）
./scripts/start-local.ps1 -Service admin-web
```

#### 可选：开启本地实时语音

```powershell
cd 02_interview_platform
./.venv/Scripts/python.exe -m pip install -r requirements-voice-api.txt
python -m venv .venv-voice
./.venv-voice/Scripts/python.exe -m pip install -r voice/requirements.txt

./scripts/start-livekit.ps1 -Install -Background
./scripts/start-local.ps1 -Service api -RealModel -Voice
```

### 4. 挂载自定义知识包（可选）

系统默认支持**无知识包模式**直接运行通用访谈。如需接入自有领域知识：

1. 按 `03_domain_knowledge` 定义的目录结构准备你的私有知识包（来源、概念、分类、访谈指引、可选热词与图片素材）。
2. 使用校验工具检查结构完整性：
   ```powershell
   cd 03_domain_knowledge
   python tools/validate_kb.py
   ```
3. 在研究者管理端创建研究主题时上传或绑定你的知识包。

---

## 测试与校验

```powershell
# 01 局部策略单测
cd 01_local_policy
python -m unittest discover -s tests -v

# 02 平台后端定向测试与前端构建校验
cd 02_interview_platform
./.venv/Scripts/python.exe -m pip install -r requirements-dev.txt
./.venv/Scripts/python.exe -m pytest tests/test_local_loop.py -q
npm run check
npm run build

# 03 知识检索框架单测
cd 03_domain_knowledge
python -m pytest tests -q

# 04 上下文与证据模块单测
cd 04_interview_intelligence
pytest -q --tb=short
```

---

## 已知边界

- 当前 `02_interview_platform` 使用进程内会话锁保证单场访谈的事件顺序与幂等，部署时请保持单 API worker。如需水平扩展多副本，需将锁与后台任务协调迁移至 PostgreSQL 或外部队列。

---

## 参与贡献与安全提示

欢迎提交 Issue 或 Pull Request。提交前请确认：

- 不包含 API 密钥、真实受访者数据、运行数据库、部署主机地址或域名信息；
- 不提交未经授权的第三方图片或商业调研数据；
- 通过改动模块对应的单元测试或构建校验。

## 开源协议

本项目采用 **[GNU Affero General Public License v3.0 (AGPL-3.0)](LICENSE)** 开源。

- 你可以自由使用、学习、自部署或基于本项目进行修改。
- 如果你修改了本项目并通过网络对外提供服务，必须按 AGPL-3.0 协议向用户提供修改后的完整源代码。
- 如需在闭源商业产品或无需履行 AGPL-3.0 开源义务的场景下使用，请联系作者获取单独的商业授权。
