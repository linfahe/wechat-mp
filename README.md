# wechat-mp

微信公众号自动化写作、排版与发布项目。

当前项目先提供本地管理、微信公众号接口验证和后续 AI Agent 集成所需的基础能力。AI 写作与发布流程已经预留页面、服务边界和开发规范，真实模型调用会按阶段接入。

## 当前能力

- Python 标准库 HTTP 服务，单端口（`APP_PORT`）同时提供 API 和 React 页面
- React + Ant Design 本地管理页面
- `.env` 环境变量统一加载、前后端自动热更新（前端改动就地增量构建 + 浏览器自动刷新，不丢失登录态）
- 启动时自动打印本地访问地址，并集成开源 `ngrok` 自动暴露外网访问地址
- 微信 `cgi-bin/token` 令牌获取与进程内自动缓存/过期重试
- 微信草稿箱全套管理接口对接（`draft/add`、`draft/update`、`draft/delete`、`draft/get`、`draft/count`、`draft/batchget`、`draft/switch`）
- 草稿箱前端管理页面：新建单/多图文或图片消息草稿、详情安全预览、编辑更新、确认删除、按 `media_id` 拉取、全量分页同步与本地搜索
- AI 模型管理：支持 OpenAI 兼容、Anthropic、Gemini 与本地 Ollama 等多协议模型配置（接口地址、模型标识、API Key 脱敏存储、默认模型、启用开关、超时/温度/自定义请求头与连通性测试）
- AI 写作工作台：选择模型生成文章提纲、一键创作结构化公众号文章、按指令 AI 润色改写、AI 审校与人工确认、多套微信公众号内联排版主题与 375px 手机预览、任务执行审计追踪，以及人工确认后一键提交/更新到微信公众号草稿箱
- SQLite 保存草稿快照（含多图文与正文缓存）、模型配置、写作文章/任务历史和脱敏接口调用日志
- CLI 草稿接口诊断与同步脚本
- 发布管理、系统设置页面与 Agent 开发规范/提示词模板

## 快速开始

```bash
cp .env.example .env
cd frontend && npm install && cd ..
./scripts/start.sh
# 或直接运行：
python3 scripts/local_runner.py
```

首次启动会自动加载根目录 `.env`、构建 `frontend/dist`、开启前后端自动热更新，并通过 `APP_PORT`（默认 `8000`）统一提供前端页面与后端 API；同时自动启动 `ngrok` 隧道，在终端打印本地访问地址与外网访问地址。Node.js 需要满足 Vite 8 的要求，建议使用 Node.js 20.19+。

也可以直接以模块方式启动纯服务进程（同样默认读取 `.env` 并监听 `APP_PORT`）：

```bash
python3 -m app
```

前端也可以单独检查和构建。

    npm --prefix frontend run typecheck
    npm --prefix frontend run build

FRONTEND_AUTO_BUILD=0 可以关闭服务启动时的自动构建，适合已经准备好 frontend/dist 的部署环境。

本地登录配置来自 `.env`。

```env
APP_USERNAME=admin
APP_PASSWORD=change-me
APP_SESSION_SECRET=replace-with-a-long-random-string
```

登录后包含工作台、草稿箱、AI 写作、模型管理、发布管理和系统设置菜单。

## 模型管理与 AI 写作

### 模型管理（`/models`）

基于 Python 标准库 `urllib.request` 实现统一模型客户端（`app/llm/client.py`），无需引入第三方 SDK，支持三类主流协议：

- `openai_compatible`：兼容 OpenAI、DeepSeek、通义千问 DashScope、智谱 GLM、Moonshot / Kimi、OneAPI / NewAPI、Ollama 本地模型等
- `anthropic`：Anthropic Messages API（`/v1/messages`）
- `gemini`：Google Gemini API（`/v1beta/models/{model}:generateContent`）

服务端路由：

- `GET /api/models`：获取已配置模型列表（API Key 仅返回脱敏摘要 `api_key_masked`，不返回明文）及常见厂商快速预设
- `POST /api/models/create` / `POST /api/models/update` / `POST /api/models/delete`：增删改模型配置（编辑时留空密钥保留原值）
- `POST /api/models/set-default`：设置默认写作模型
- `POST /api/models/test`：测试已保存模型或当前表单参数的连通性与延迟

### AI 写作与草稿提交（`/writing`）

AI 写作工作台采用「先建草稿文章记录 Idea -> 进入草稿持续迭代创作（初创 / 重新创作 / 二创 / 三创） -> AI 单独生成候选标题与摘要 -> 审校排版 -> 人工确认提交微信草稿箱」的迭代流程：

- `GET /api/writing/meta`：获取微信排版主题、可用模型与本地草稿可复用的封面 `thumb_media_id`
- `GET /api/writing/articles` / `GET /api/writing/articles/detail`：草稿文章列表（支持按草稿名称、标题、Idea、标签搜索和状态筛选）、详情、历史版本快照（`revisions`）与 AI 任务审计记录
- `POST /api/writing/articles/create` / `update` / `delete`：创建草稿文章（含 `draft_name` 草稿名称、`idea_notes` 灵感备忘、`tags` 标签）、保存修改或手动创建版本快照
- `POST /api/writing/outline`：AI 生成备选标题与结构化提纲
- `POST /api/writing/generate`：按所选模型创作初稿或对已有文章执行「重新创作」（支持传入新方向提示 `regenerate_hint`，自动保留旧版本快照）
- `POST /api/writing/rewrite`：按优化模式（润色打磨 / 扩写深化 / 精简干货 / 换风格重塑 / 按审校修复）与自定义指令进行二创、三创多轮迭代优化
- `POST /api/writing/generate-title` / `POST /api/writing/generate-digest`：独立调用 AI 批量生成多角度公众号候选标题（含 32 字校验）与多风格摘要/导语（含 120 字校验）
- `POST /api/writing/generate-cover-prompt`：独立调用 AI 生成适配微信公众号「AI 配图」与 Midjourney/Flux 的多风格封面图提示词方案（含中英文提示词、负向词、配色与 `2.35:1` / `1:1` 裁剪构图建议，持久化保存并支持一键复制）
- `POST /api/writing/revisions/restore`：一键预览并回滚恢复到任意历史版本（恢复操作本身也会生成新版本号，不丢失现有内容）
- `POST /api/writing/review` / `POST /api/writing/approve`：AI 审校（检查事实、逻辑、敏感表述和微信格式限制，支持一键将审校意见带入二创）与人工确认标记
- `POST /api/writing/render-html`：支持 4 套微信公众号内联排版主题实时切换并经过白名单 HTML 安全清洗
- `POST /api/writing/submit-draft`：强制要求 `confirmed=true` 人工确认后调用服务层 `DraftService` 提交新建或更新微信公众号草稿，并记录关联 `wechat_media_id` 与任务日志

### 在正文中使用 Mermaid 图表

在「AI 写作」的「Markdown 正文」里输入或粘贴带语言标记的完整代码块，例如

````markdown
```mermaid
flowchart TD
  A[撰写文章] --> B{人工确认}
  B -->|通过| C[保存微信草稿]
  B -->|修改| A
```
````

1. 等待「PNG 已就绪」，点击「查看图表」检查手机排版。编辑含图表的 Markdown 会自动同步排版。若要手动调整 HTML，建议先改完 Markdown，再编辑 HTML 并保留 `data-mermaid` 图片标记。
2. 点击「提交到草稿箱」，核对图片、标题和封面素材 ID。勾选确认并提交后，服务端才会上传正文图片，再新建或更新微信草稿。重复图表每次提交只上传一次。此操作不会群发。
3. 本地文章及历史版本保留源码，微信草稿和草稿缓存使用微信返回的图片地址。旧版自动排版的 Mermaid 代码块可直接预览。手动改过的旧 HTML 若无法匹配，请先保存快照，再在「微信 HTML」中选择「从 Markdown 覆盖生成」。

前端新增 `mermaid` 依赖，用于在浏览器隔离环境中离线绘图，Canvas 将 SVG 转成白底 PNG。升级时在项目根目录执行 `npm --prefix frontend ci` 和 `npm --prefix frontend run build`。后端只用 Python 标准库。也可自行导出 PNG，直接在微信后台插入图片。

排版接口 `POST /api/writing/render-html` 返回 `content_html` 和按出现顺序排列的 `mermaid_diagrams`，每项包含源码标识 `id`、源码 `source`、起始行 `line` 和格式问题 `error`。提交接口 `POST /api/writing/submit-draft` 接收 `confirmed: true` 和 `mermaid_images`，后者以标识为键、PNG 的纯 Base64 字符串为值。无图文章可省略该字段。

单图须小于 1 MB，浏览器会尝试降低分辨率以适应限制。去重后的图片编码总量最多 8 MB，整个请求最多 10 MB。渲染失败请按提示检查代码块或拆分大图。图片与正文不匹配时返回 `mermaid_validation`，上传失败时返回 `mermaid_upload`，并停止提交。此前已上传成功的图片可能留在微信端，再次提交会重新上传。

微信接口可查阅[上传发表内容中的图片](https://developers.weixin.qq.com/doc/subscription/api/material/permanent/api_uploadimage.html)和[新增草稿](https://developers.weixin.qq.com/doc/subscription/api/draftbox/draftmanage/api_draft_add.html)。

## 草稿箱接口对接与验证

当前已完整对接微信公众平台草稿箱管理 7 个官方接口，并拓展了全量同步、本地检索、安全预览与确认保护能力：

| 微信官方接口 | 本地服务端路由 | 功能说明 |
| --- | --- | --- |
| `POST /cgi-bin/draft/add` | `POST /api/wechat/drafts/add` | 新建草稿（支持单/多图文 `news`、图片消息 `newspic`、封面裁剪 `cover_info`、商品 `product_info`，UTF-8 原文传输不转义中文） |
| `POST /cgi-bin/draft/update` | `POST /api/wechat/drafts/update` | 按 `media_id` 与文章位置 `index` 更新指定子文章 |
| `POST /cgi-bin/draft/delete` | `POST /api/wechat/drafts/delete` | 永久删除草稿（服务层强制要求 `confirmed=true` 人工确认，并同步清理本地缓存） |
| `POST /cgi-bin/draft/get` | `POST /api/wechat/drafts/get` | 按 `media_id` 获取草稿完整详情并写入本地 SQLite |
| `GET /cgi-bin/draft/count` | `GET /api/wechat/drafts/count` | 获取微信草稿箱实时总数与本地缓存总数 |
| `POST /cgi-bin/draft/batchget` | `POST /api/wechat/drafts/batchget` | 分页拉取草稿列表并保存快照（`no_content=1` 且 `update_time` 未变时自动保留本地已缓存正文） |
| `POST /cgi-bin/draft/switch` | `POST /api/wechat/drafts/switch` | 查询（`checkonly=1`）或设置草稿箱开关（微信官方已标记废弃并全量开放；开启需人工二次确认） |
| 拓展：`draft/count` + `draft/batchget` | `POST /api/wechat/drafts/sync` | 一键分页全量同步微信草稿到本地 SQLite，可选清理已失效缓存 |
| 本地缓存检索 | `GET /api/drafts/local` / `GET /api/drafts/local/detail` | 支持关键词搜索本地草稿与读取详情 |

CLI 诊断脚本支持：

```bash
python3 scripts/check_draft_permission.py                     # 验证 draft/batchget
python3 scripts/check_draft_permission.py --only-count        # 调用 draft/count
python3 scripts/check_draft_permission.py --check-switch      # 调用 draft/switch?checkonly=1
python3 scripts/check_draft_permission.py --media-id MEDIA_ID # 调用 draft/get
python3 scripts/check_draft_permission.py --sync-all --with-content  # 全量同步含正文
```

请求成功会保存草稿快照和脱敏后的调用日志（自动过滤 `access_token`、`AppSecret`、`Cookie` 等敏感字段）。请求失败会保留微信 `errcode`、`errmsg`，并提示常见的权限、AppID、令牌、素材 ID、字数限制和 IP 白名单问题。

## 本地动态运行与外网穿透

`scripts/start.sh` 与 `scripts/local_runner.py` 默认加载项目根目录的 `.env` 文件，通过 `APP_PORT` 统一提供前后端访问，自动开启热更新，并默认使用 `ngrok` 暴露外网地址：

```bash
./scripts/start.sh
python3 scripts/local_runner.py
python3 scripts/local_runner.py --no-ngrok
python3 scripts/local_runner.py --no-reload
python3 scripts/local_runner.py --environment dev
python3 scripts/local_runner.py --env-file .env.shared --env-file .env.personal
python3 scripts/local_runner.py --no-reload --target scripts.check_draft_permission:main
python3 scripts/local_runner.py --no-reload --target ./scripts/check_draft_permission.py:main
```

- 默认仅加载并监听项目根目录下的 `.env`；修改、新增或删除 `.env` 中的配置项（或新建 `.env`）都会触发自动重启并重新加载。
- 仅修改 `frontend/src` 等前端源码时，自动执行快速重建并通过内置开发 SSE 通道刷新浏览器，无需重启 Python 进程，也不会丢失本地登录态。
- 修改 `.py` 文件时自动重启 Python 进程，若 `APP_PORT` 和 `NGROK_*` 未变化，已建立的 `ngrok` 外网隧道与地址保持不变。
- 若修改了 `.env` 中的 `APP_PORT` 或 `NGROK_*` 配置，`ngrok` 隧道会自动切换到新端口并重新打印访问地址。
- 传入 `--no-ngrok`（或在 `.env` 设置 `NGROK_ENABLED=0`）可关闭外网穿透；支持在 `.env` 中通过 `NGROK_BIN`、`NGROK_CONFIG`、`NGROK_URL`、`NGROK_AUTHTOKEN`、`NGROK_POOLING_ENABLED` 自定义 ngrok 或自建开源 ngrok 客户端。
- 传入 `--no-reload` 可关闭热更新（适合一次性脚本或调试）；传入 `--reload` 可显式声明开启热更新。
- 传入 `--env-file` 可显式指定一个或多个 dotenv 文件（按传入顺序由低到高覆盖）。
- 传入 `--environment <name>` 时，按以下顺序分层加载（由低到高覆盖）：

```text
.env
.env.<environment>
.env.local
.env.<environment>.local
```

系统环境变量默认优先。增加 `--override` 后，dotenv 文件可以覆盖已有系统环境变量。

## Agent 开发文档

- [`AGENTS.md`](AGENTS.md)，代码 Agent 在本仓库中的工作规范
- [`docs/ai-agent-development.md`](docs/ai-agent-development.md)，Agent 系统设计、任务流和实现路线
- [`docs/agent-system-prompt.md`](docs/agent-system-prompt.md)，主 Agent 提示词骨架
- [`docs/prompts/article-writer.md`](docs/prompts/article-writer.md)，文章写作 Agent 提示词
- [`docs/prompts/article-reviewer.md`](docs/prompts/article-reviewer.md)，文章审校 Agent 提示词
- [`docs/prompts/article-publisher.md`](docs/prompts/article-publisher.md)，发布检查 Agent 提示词

## 项目结构

```text
app/                        # 配置、认证、数据库、服务、网页、前端构建、ngrok 隧道与微信客户端
frontend/                   # React + Ant Design 前端源码和 Vite 构建配置
scripts/                    # 本地启动脚本（start.sh / local_runner.py）和接口检查脚本
docs/                       # Agent 设计和提示词文档
tests/                      # 单元测试
```

## 开发检查

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -v
npm --prefix frontend run typecheck
npm --prefix frontend run build
git diff --check
```

## 安全边界

- `.env`、AppSecret 和会话密钥不提交到仓库
- 当前登录会话保存在进程内存中，服务重启后需要重新登录
- 当前密码使用 `.env` 直接校验，适合本地运行
- 发布动作必须经过明确的人类确认
- Agent 只能通过受控服务调用微信接口
- AI 生成内容、微信草稿和发布记录需要保留来源与状态

## 迭代路线

### 第一阶段

- 完成公众号凭证和草稿接口验证
- 完成本地登录、菜单和 SQLite 基础记录
- 完成 Agent 任务协议和提示词模板

### 第二阶段

- 增加文章、素材、版本和任务数据表
- 接入统一模型客户端
- 增加选题、提纲、正文和审校任务
- 支持文章预览和草稿构建

### 第三阶段

- 接入微信草稿创建、更新和发布接口
- 增加发布前检查和人工确认页面
- 增加任务队列、重试和审计记录
- 将本地会话升级为持久化认证和权限系统

## 相关资料

- 微信公众平台开发文档 https://developers.weixin.qq.com/doc/subscription/guide/dev/
- 本机远程发布网关参考方案 `/Users/linfahe/Documents/Codex/2026-05-26/hermes-agent/wechat-agent-publisher-requirements.md`
- 本机公众号写作提示词 `/Users/linfahe/development/workspace/blog/src/daydayup/AI/公众号/提示词.txt`
