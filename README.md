# wechat-mp

微信公众号自动化写作、排版与发布项目。

当前项目先提供本地管理、微信公众号接口验证和后续 AI Agent 集成所需的基础能力。AI 写作与发布流程已经预留页面、服务边界和开发规范，真实模型调用会按阶段接入。

## 当前能力

- Python 标准库 HTTP 服务，单端口（`APP_PORT`）同时提供 API 和 React 页面
- React + Ant Design 本地管理页面
- `.env` 环境变量统一加载、前后端自动热更新（前端改动就地增量构建 + 浏览器自动刷新，不丢失登录态）
- 启动时自动打印本地访问地址，并集成开源 `ngrok` 自动暴露外网访问地址
- 微信 `cgi-bin/token` 令牌获取
- 微信 `cgi-bin/draft/batchget` 草稿批量获取接口验证
- SQLite 保存草稿快照和接口调用日志
- CLI 权限检查脚本
- AI 写作、发布管理、系统设置页面骨架
- Agent 开发规范和提示词模板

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

登录后包含工作台、草稿箱、AI 写作、发布管理和系统设置菜单。

## 草稿接口权限验证

```bash
python3 scripts/check_draft_permission.py
```

服务端会先获取 `access_token`，再调用草稿批量获取接口。

```http
POST https://api.weixin.qq.com/cgi-bin/draft/batchget?access_token=ACCESS_TOKEN
Content-Type: application/json

{"offset": 0, "count": 1, "no_content": 1}
```

当前实现把 `count` 限制在 1 到 20，默认只拉取 1 条并设置 `no_content=1`。请求成功会保存草稿快照和调用日志。请求失败会保留微信 `errcode`、`errmsg`，并提示常见的权限、AppID、令牌和 IP 白名单问题。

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
