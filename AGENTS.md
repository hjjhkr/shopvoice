# AGENTS.md: rules for anyone changing ShopVoice (people and AI agents)

**`main` is live.** A server polls GitHub every minute and deploys every new commit on `main` by itself: it pulls,
checks, and restarts the public service at https://shop.dfuaix9nq1.com. Nobody watches it happen. So a merge that
the server cannot deploy on its own either takes the service down or is rolled back, and the owner finds out later.

This file says what the automatic deploy depends on (the **deployment contract**), what is safe to change, and how
to flag a change that needs a person.

> **AI agents: before you open or merge a pull request, check your diff against the contract below.** If the change
> breaks any rule in "Needs a manual deploy", you MUST put `[deploy:manual]` in the pull request title, write the
> steps in a `## Deploy steps` section of the description, and tell the person you are working for, in plain words,
> that this change will NOT go live by itself and why. Never work around the contract to make a deploy pass.

---

## How a merge reaches the live service

Every minute the server runs this (the script lives on the server, not in this repo):

1. **Fetch** `origin/main`. Nothing new: stop.
2. **Hold** (deploy nothing, alert the owner) when any of these is true:
   - a new commit's subject, or a merged pull request's title, **starts with** `[deploy:manual]` (a mention anywhere
     else does not count);
   - `main` was rewritten (the live commit is no longer in its history: force push, rebase, reset);
   - this exact commit already failed (it waits for the next commit).
3. **Fast-forward** the server's checkout. If `pyproject.toml` changed: `uv pip install -e ".[eval,dev]"` into the
   existing Python 3.12 virtualenv.
4. **Precheck** the new code with `deploy/precheck.py`, taken from the version that is live now (so a commit cannot
   weaken the check that judges it):
   - every module under `src/` compiles;
   - `voice_agent.mcp_server.server` imports and the LangGraph graph builds;
   - `src/voice_agent/ui/app.py` runs headless (Streamlit `AppTest`) in **both** views without an exception.
5. **Restart** the service and wait up to 2 minutes for `http://127.0.0.1:8501/_stcore/health` to answer `ok`.
6. **Any failure** in 3 to 5: reset to the previous commit, restart it, alert the owner, skip this commit.
7. **Success**, but a file listed in `deploy/protected-paths` changed: deployed, and the owner is alerted to watch it.

At every start the service also injects `deploy/browser-shim.js` into Streamlit's `index.html`
(`deploy/inject_browser_shim.py`). The shim adds polyfills for older browsers, reports start-up errors as
`GET /_diag/browser?k=…&m=…` (visible in the server's access log), and replaces a blank page with a hint after 15 s.
It runs before Streamlit's own code in every browser, so keep it plain ES2017, never let it throw, and never put
`</script>` in it.

Run the same precheck yourself before you merge:

```bash
.venv/bin/python deploy/precheck.py        # from the repo root; prints PRECHECK OK
.venv/bin/python -m pytest
```

## The deployment contract

The server runs, from the repo root:

```bash
.venv/bin/python -m streamlit run src/voice_agent/ui/app.py \
  --server.port 8501 --server.address 0.0.0.0 --server.headless true --server.fileWatcherType none
```

behind Caddy (HTTPS, WebSockets) at the site root. What it relies on:

| # | Contract | Why |
|---|---|---|
| 1 | **Entry point** `src/voice_agent/ui/app.py` stays where it is and stays a Streamlit page. | The service command and the health check (`/_stcore/health`, `/_stcore/stream`) depend on it. |
| 2 | **Port, address, base path** are set by the server. Do not set `server.port`, `server.address`, `server.baseUrlPath` or `server.enableXsrfProtection` in `.streamlit/config.toml`. | Caddy proxies `127.0.0.1:8501` at `/`. |
| 3 | **Install** is `uv pip install -e ".[eval,dev]"` on **Python 3.12**, macOS, Apple Silicon. The extras `eval` and `dev` must exist. New dependencies must install from PyPI with that command alone. | That is the only install step the server runs. |
| 4 | **Configuration** comes from `.env`, which is **not in git**. The server's `.env` sets the variables in `.env.example`. A new setting must have a working default in `src/voice_agent/config.py` (or where it is read) and be added to `.env.example`, commented. Never rename or remove a variable the server already uses. | Nobody updates the server's `.env` when you merge. |
| 5 | **Data** lives in `data/` (not in git): `data/processed/products.parquet` and the Chroma index in `data/chroma`, built once by `scripts/build_index.sh`. Code must keep reading the existing files: same columns, same collection name, same embedding model. | The deploy never rebuilds the index (it takes ~10 minutes). |
| 6 | **MCP** server is started by the app as `python -m voice_agent.mcp_server.server --transport stdio`. Keep that module path and transport. | Spawned at runtime. |
| 7 | **Startup** must reach a healthy page within 2 minutes. Load models in the background, never in a blocking step at import time. | The health check gives up after 2 minutes and rolls back. |
| 8 | **Runtime writes** go to `logs/` (or other git-ignored paths) only. Never write to a tracked file while running. | A modified tracked file stops the next fast-forward. |
| 9 | **History**: `main` only moves forward. Merge pull requests; never force-push, rebase or reset `main`. | A rewritten `main` stops automatic deploys. |
| 10 | **Secrets**: never commit `.env`, keys or `data/`. | They are in `.gitignore` for a reason. |
| 11 | **Several users at once** (about 10). Keep per-user state in `st.session_state`; anything shared across users (models, the MCP client, caches) must be safe to call from several threads. | It is a public service. |

## Safe to change (deploys by itself)

Prompts, graph nodes and rules, retrieval ranking that reads the existing index, UI and styling, docs, evals, tests,
new optional settings with defaults, new PyPI dependencies. If such a change touches a file in
`deploy/protected-paths`, it still deploys, and the owner gets a heads-up.

## Needs a manual deploy: mark it `[deploy:manual]`

Any change that breaks a row of the contract, for example:

- the index has to be rebuilt (ingest output columns, embedding model or provider, collection name, document text);
- a new **required** setting or API key, or a renamed or removed one;
- a system package or anything that `uv pip install -e ".[eval,dev]"` cannot install, or a Python version change;
- moving or renaming `src/voice_agent/ui/app.py`, leaving Streamlit, changing the port or base path;
- a one-off migration of `data/` or `logs/`;
- a startup that needs more than 2 minutes.

How to mark it:

1. Pull request title starts with `[deploy:manual]` (the merge commit keeps it, and that is what the server reads).
2. The description has a `## Deploy steps` section: exactly what to run or set on the server, in order.
3. Tell the person you work for, in plain words: this change will not go live by itself; the live site keeps the
   previous version until someone runs the deploy steps.

The server then keeps serving the current version and alerts the owner. When unsure whether a change is deployable,
mark it: a held deploy costs a few minutes, a broken one takes the site down.

---

## 中文摘要

- **`main` 就是线上版本。** 服务器每分钟检查一次 `main`，有新提交就自动拉取、预检、重启 https://shop.dfuaix9nq1.com 。新版本预检失败或启动不了，会自动回滚到上一版，并通知负责人。
- **合并前**请在仓库根目录运行 `.venv/bin/python deploy/precheck.py`（应输出 `PRECHECK OK`）和 `pytest`。
- **核心契约**（上面的表格）：入口文件 `src/voice_agent/ui/app.py` 和 Streamlit 不能换；端口和路径由服务器决定；依赖必须能用 `uv pip install -e ".[eval,dev]"`（Python 3.12）装上；新配置项必须有默认值，旧配置名不能改；`data/` 里的索引不会自动重建；启动必须在 2 分钟内完成；运行时不能改动 git 跟踪的文件；`main` 不能 force push；要支持约 10 人同时使用。
- **违反契约的改动不能自动上线**：PR 标题必须以 `[deploy:manual]` 开头，描述里写 `## Deploy steps`（服务器上要执行的具体步骤），并明确告诉提出需求的人"这次改动不会自动上线，原因是……"。服务器看到这个标记会暂停自动部署，继续运行旧版本，并通知负责人。
- 拿不准时就加标记：暂停部署只耽误几分钟，部署坏了网站就挂了。
