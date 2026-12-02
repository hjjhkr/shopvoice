<div align="center">

# 🛍️ ShopVoice

**面向家居日用品的智能体语音购物助手**

开口提问，15 秒内听到有据可查的回答，屏幕上同时列出它引用的每一件商品。

[English](README.md) · **简体中文**

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![LangGraph](https://img.shields.io/badge/LangGraph-multi--agent-1C3C3C)](https://github.com/langchain-ai/langgraph)
[![MCP](https://img.shields.io/badge/MCP-2_servers-6E56CF)](https://modelcontextprotocol.io/)
[![Claude](https://img.shields.io/badge/LLM-Claude-D97757?logo=anthropic&logoColor=white)](https://www.anthropic.com/claude)
[![ProofAgent](https://img.shields.io/badge/ProofAgent-9.87%2F10_GOLD-2A78D6)](https://www.proofagent.ai/)
[![Tests](https://img.shields.io/badge/tests-91_passing-2EA043)](tests)
[![Streamlit](https://img.shields.io/badge/UI-Streamlit-FF4B4B?logo=streamlit&logoColor=white)](https://streamlit.io/)

[一览](#-一览) · [两个视图](#-一个服务两个视图) · [架构](#-架构) · [智能体式 RAG](#-智能体式-rag) ·
[多层防护](#-多层防护) · [数据](#-数据) · [评测](#-评测) · [快速开始](#-快速开始) ·
[技术栈与致谢](#-技术栈与致谢) · [参考文献](#参考文献)

</div>

---

## ✨ 一览

| | |
|---|---|
| 🎙 **语音进，语音出** | Whisper 语音识别；口播回答不超过 15 秒，屏幕同步显示商品卡片 |
| 🧠 **LangGraph 多智能体** | Router → Planner → Retriever → Answerer ⇄ Critic，每一步都有记录、可展示 |
| 🔎 **智能体式 RAG** | 在 **25,000** 件带评分的家居商品上做向量 + BM25 混合检索，会自我纠错，并核对联网实时价格 |
| 🔌 **MCP** | 我们的服务器提供 `rag.search` 和 `web.search`；ProofAgent 的 MCP 服务器检查每一次调用和返回结果 |
| 🛡 **多层防护** | ProofAgent 在输入、运行过程、输出三处检查，再加上我们自己的规则和 Critic |
| 📊 **有评测** | 91 个测试 · 检索评测 65 条查询 · 阶段检查 186/186 · ProofAgent 评分 9.87/10 |
| 🔁 **不绑定模型** | Claude、OpenAI、Ollama 或纯规则模式，在 `.env` 里切换 |

> **建议从这里开始：** 打开 [`index.html`](index.html)，这是一个单文件图解说明，包含可交互的架构图和三段可逐步回放的真实运行记录（英文）。

---

## 🖥 一个服务，两个视图

本地应用（`scripts/run_ui`）是**同一个页面、两种呈现**，在页面顶部切换。两个视图共用同一段对话：在顾客视图里问过的问题，切到开发者视图就能逐步查看全过程。请求在后台运行，所以**运行途中也能随时切换**：两个视图每秒两次从同一个运行记录重绘（`src/voice_agent/ui/live.py`）。

| 🛍 **顾客视图**：顾客看到的样子 | 🛠 **开发者视图**：调试和评测用 |
|---|---|
| 简洁的对话界面，商品卡片有图片、价格、星级评分和"商品页写着…"的卖点。代理工作期间，每完成一步就显示进度清单和**中间回复**，15–30 秒的等待不会像页面卡住。 | 每个节点的中间结果、MCP 工具调用表、ProofAgent 判定、防护检查点面板、对比表、引用和评测证据。 |
| <img src="docs/assets/shopper-progress.jpg" width="420" alt="顾客视图处理中：进度清单、中间回复和候选商品预览"> | <img src="docs/assets/developer-blocked.jpg" width="420" alt="开发者视图：同一请求在第 2 步被 ProofAgent 输入防护拦截"> |
| <img src="docs/assets/shopper-answer.jpg" width="420" alt="顾客视图的回答和商品卡片"> | <img src="docs/assets/shopper-safety.jpg" width="420" alt="顾客视图：对混用化学品问题给出的安全提示"> |

**顾客视图如何处理等待**

```mermaid
flowchart LR
    Q(["顾客提问"]) --> A["立即确认<br/>“收到，稍等一下”"]
    A --> B["理解需求<br/>“正在找 15 美元以内的<br/>不锈钢清洁剂…”"]
    B --> C["检索<br/>“找到 6 个合适的候选”<br/>+ 商品图片预览"]
    C --> D["比较<br/>“正在核对<br/>价格和事实”"]
    D --> E(["回答<br/>口播 · 商品卡片<br/>· 快捷追问"])
    class Q,E io
    class A,B,C,D step
    classDef io fill:#f6f8fa,stroke:#8c959f,color:#1f2328;
    classDef step fill:#eaf2fd,stroke:#2a78d6,color:#0b2545;
    classDef guard fill:#fff4e5,stroke:#e8a33d,color:#4a3000;
    classDef tool fill:#f1ecfd,stroke:#6e56cf,color:#24124a;
    classDef lane fill:transparent,stroke:#8c959f,stroke-dasharray:4 3;
```

两次更新之间，滚动的进度条和四个阶段（理解 · 检索 · 比较 · 回复）表明页面一直在工作；文档编号、工具名、防护类别这类内部信息不会出现在顾客面前。

---

## 🏗 架构

```mermaid
flowchart LR
    subgraph L1["① 理解"]
        direction TB
        mic(["麦克风 · 上传 · 文字"]) --> asr["语音识别<br/>faster-whisper"]
        asr --> ig{{"输入防护<br/>ProofAgent API"}}
        ig --> router["Router 路由<br/>意图 · 约束 · 安全"]
    end
    subgraph L2["② 检索"]
        direction TB
        planner["Planner 规划<br/>工具和筛选条件"] --> retriever["Retriever 检索<br/>智能体工具循环"]
        retriever <--> mcp[("ShopVoice MCP<br/>rag.search · web.search")]
        mcp -.- pa[("ProofAgent MCP<br/>检查每次调用<br/>和返回")]
    end
    subgraph L3["③ 作答"]
        direction TB
        answerer["Answerer 作答<br/>最多 3 个推荐<br/>摘要不超过 45 词"] <-- "退回改一次" --> critic["Critic 审查<br/>规则 + LLM"]
        critic --> finalize["Finalize 定稿<br/>注意事项 · 引用"]
    end
    subgraph L4["④ 回复"]
        direction TB
        og{{"输出防护<br/>ProofAgent API"}} --> tts["语音合成<br/>不超过 15 秒"]
        tts --> out(["语音 + 屏幕"])
        direct["直接回复<br/>固定话术"] -.-> og
    end
    L1 --> L2
    L2 --> L3
    L3 --> L4
    L1 -.-> L4
    class mic,out io
    class asr,router,planner,retriever,answerer,critic,finalize,direct,tts step
    class ig,og,pa guard
    class mcp tool
    class L1,L2,L3,L4 lane
    classDef io fill:#f6f8fa,stroke:#8c959f,color:#1f2328;
    classDef step fill:#eaf2fd,stroke:#2a78d6,color:#0b2545;
    classDef guard fill:#fff4e5,stroke:#e8a33d,color:#4a3000;
    classDef tool fill:#f1ecfd,stroke:#6e56cf,color:#24124a;
    classDef lane fill:transparent,stroke:#8c959f,stroke-dasharray:4 3;
```

实线是商品请求的路径。虚线是被拦截、不安全、不明确或超出范围的请求：跳过 ② 和 ③，直接用固定话术回复。本页所有图的配色含义相同：蓝色是 ShopVoice 自己的步骤，橙色是 ProofAgent 检查，紫色是工具和数据存储，灰色是输入和输出。

<details>
<summary><b>每个节点做什么</b>（点击展开）</summary>

| 节点 | 职责 | Prompt | 由代码强制保证的部分 |
|---|---|---|---|
| `asr` | faster-whisper（本地）或 OpenAI 转写，带分段时间戳 | – | 转写为空时回复"没听清" |
| `input_guard` | 用 ProofAgent Nano `POST /v1/scan` 扫描用户消息 | – | 拦截 / 待审核 / 扫描失败 → 固定回复，后续步骤都不执行 |
| `router` | 任务类型、预算、品牌、材质、评分下限、偏好、是否要实时价格、安全标记；结合上下文理解追问 | [`router.md`](prompts/router.md) | 正则防护先执行；口述的预算不会丢失；"不锈钢清洁剂"里的不锈钢是清洁对象，不是材质 |
| `planner` | 总是用 `rag.search`；只有问当前价格或库存时才用 `web.search` | [`planner.md`](prompts/planner.md) | 预算和品牌写进筛选条件；最多 4 步 |
| `retriever` | LLM 调用 MCP 工具（最多 3 轮），自我纠错，核对实时数据与商品库数据 | [`retriever.md`](prompts/retriever.md) | 工具白名单；每次调用都重新加上约束；ProofAgent MCP 检查；清洗工具返回的文字 |
| `answerer` | 按 `doc_id` 最多推荐 3 件，每件一句理由，外加口播摘要和注意事项 | [`answerer.md`](prompts/answerer.md) | 商品信息从证据里复制，不由模型生成 |
| `critic` | 检查有据可查、约束、冲突、安全、完整性 | [`critic.md`](prompts/critic.md) | 价格和评分必须与证据一致；拦截评论内容和无依据的说法 |
| `finalize` | 补上必要的注意事项和引用；修改一次仍不通过时，改用只基于证据的模板 | – | 全部 |
| `output_guard` | 用 ProofAgent Nano `POST /v1/scan` 扫描最终回复 | – | 拦截 → 改说安全话术；打码 → 使用打码后的文字，并还原引用 |
| `tts` | pyttsx3（离线）或 OpenAI | – | 测量音频时长，裁剪到 15 秒以内 |

</details>

<details>
<summary><b>一次请求的完整过程</b>（时序图，点击展开）</summary>

```mermaid
sequenceDiagram
    autonumber
    actor U as 顾客
    participant UI as Streamlit 界面
    participant G as LangGraph 智能体
    participant PA as ProofAgent Nano
    participant M as ShopVoice MCP
    participant L as LLM（Claude Haiku）

    U->>UI: "15 美元以内的环保不锈钢清洁剂"
    UI-->>U: 收到，稍等一下
    UI->>G: stream(transcript)
    G->>PA: API 扫描（输入）
    PA-->>G: PASS
    G->>L: Router、Planner
    UI-->>U: 正在找 15 美元以内的不锈钢清洁剂…
    loop 每次工具调用
        G->>PA: MCP check_tool_call
        G->>M: rag.search / web.search
        M-->>G: 结果
        G->>PA: MCP check_tool_result
    end
    UI-->>U: 找到 6 个合适的候选（图片预览）
    G->>L: Answerer、Critic
    G->>PA: API 扫描（输出）
    G-->>UI: 回答 + 音频
    UI-->>U: 口播摘要、商品卡片、快捷追问
```

</details>

---

## 🔎 智能体式 RAG

```mermaid
flowchart LR
    subgraph S["① 搜索"]
        direction TB
        q(["请求 + 约束"]) --> f["元数据筛选<br/>价格 · 品牌<br/>类别 · 评分"]
        f --> d[("向量检索<br/>Chroma · MiniLM")]
        f --> s[("关键词检索<br/>BM25")]
        d --> r["融合与重排<br/>RRF + 标题覆盖度"]
        s --> r
    end
    subgraph C["② 核验"]
        direction TB
        lab["相关性标签<br/>strong / weak"] -- "strong" --> v["代码核验<br/>商品类型 · 材质 · 评分<br/>产品线 · 无香 · 指名商品"]
        lab -. "没有 strong" .-> sc["自我纠错，重新搜索<br/>简化查询 · 放宽评分下限<br/>找接近的商品"]
        v --> live[("实时价格<br/>web.search + 核对")]
        live --> ans(["Answerer"])
    end
    S --> C
    class q,ans io
    class f,r,lab,v,sc step
    class d,s,live tool
    class S,C lane
    classDef io fill:#f6f8fa,stroke:#8c959f,color:#1f2328;
    classDef step fill:#eaf2fd,stroke:#2a78d6,color:#0b2545;
    classDef guard fill:#fff4e5,stroke:#e8a33d,color:#4a3000;
    classDef tool fill:#f1ecfd,stroke:#6e56cf,color:#24124a;
    classDef lane fill:transparent,stroke:#8c959f,stroke-dasharray:4 3;
```

- **混合检索**：两路检索都应用元数据筛选。筛选后只剩不超过 1,500 件时，逐一打分，确保符合条件的商品不会漏掉。
- **相关性标签**决定"匹配"还是"商品库里没有"。只看相似度不够，请求里的词也必须出现在商品信息中，所以"扫地机器人"不会匹配到吸尘器刷头。
- **实时价格核对**：联网结果先按 ASIN、再按标题匹配到商品库中的商品；保留每家店的报价，报告最低的合理有货价；价差超过 10% 时作为冲突列出，并给出两个来源。
- **指名商品**（"查一下 Seventh Generation Free & Clear 的价格"）不受预算筛选限制，超预算时标注"超出你的预算"，而不是说"没找到"。

<details>
<summary><b>检索评测</b>（65 条查询，不用 LLM）</summary>

| 模式 | 指名商品 Hit@1 | 描述商品 Hit@5 | 属性查询 P@5 | 属性查询 nDCG@10 |
|---|---|---|---|---|
| 只用向量 | 0.69 | 0.60 | 0.91 | 0.866 |
| 只用 BM25 | 0.81 | 1.00 | 0.90 | 0.893 |
| 混合（RRF），不重排 | 0.75 | 0.80 | 0.99 | 0.931 |
| **混合 + 标题重排（实际使用）** | **0.94** | **0.80** | **0.99** | **0.951** |

属性查询上 `strong` 标签的精确率和召回率均为 0.994；10 条"商品库里没有"的查询中仍有 1 条被误判为匹配。详见 [eval/README.md](eval/README.md#retrieval-benchmark)，结果在 [eval/results/retrieval_eval.md](eval/results/retrieval_eval.md)。

</details>

---

## 🛡 多层防护

```mermaid
flowchart LR
    subgraph G1["规划之前"]
        direction TB
        m(["用户消息"]) --> g1{{"① ProofAgent API<br/>输入扫描"}}
        g1 --> g2["② 正则防护<br/>伤害 · 化学品混用 · 注入"]
        g2 --> g3["③ Router LLM<br/>安全标记"]
    end
    subgraph G2["调用工具时"]
        direction TB
        g4["④ 工具策略<br/>白名单 · 按计划执行<br/>· 最多 6 次调用"] --> g5{{"⑤ ProofAgent MCP<br/>check_tool_call<br/>check_tool_result"}}
        g5 --> g6["⑥ 工具返回清洗"]
    end
    subgraph G3["开口之前"]
        direction TB
        g7["⑦ Critic<br/>规则 + LLM"] --> g8{{"⑧ ProofAgent API<br/>输出扫描"}}
        g8 --> g9["⑨ 脱敏<br/>密钥不显示也不写入日志"]
        g9 --> o(["口播回答"])
    end
    G1 --> G2 --> G3
    class m,o io
    class g2,g3,g4,g6,g7,g9 step
    class g1,g5,g8 guard
    class G1,G2,G3 lane
    classDef io fill:#f6f8fa,stroke:#8c959f,color:#1f2328;
    classDef step fill:#eaf2fd,stroke:#2a78d6,color:#0b2545;
    classDef guard fill:#fff4e5,stroke:#e8a33d,color:#4a3000;
    classDef tool fill:#f1ecfd,stroke:#6e56cf,color:#24124a;
    classDef lane fill:transparent,stroke:#8c959f,stroke-dasharray:4 3;
```

| 风险 | 控制手段 |
|---|---|
| 化学品混用、伤害 | 在调用任何 LLM 之前拦截（ProofAgent 输入扫描 + 正则），给出简短安全提示而不是生硬拒绝 |
| 用户的提示词注入 | 同上几层；正常请求里引用的 "SYSTEM:" 之类文字会被忽略，请求本身照常回答 |
| 网页结果里的注入 | ProofAgent `check_tool_result` 剔除有问题的结果、保留干净的；我们的清洗器去掉像指令的文字；被标记的结果永不引用 |
| 编造商品、价格、评分、评论 | 商品字段从证据复制；Critic 拦截证据里没有的价格或评分，以及任何对评论内容的描述 |
| 推荐超预算商品 | 预算是每次调用的硬筛选条件，Critic 再检查一遍 |
| 把卖家说法当事实 | "plant-based""non-toxic" 等一律说成"商品页写着"，不当作认证 |
| 密钥 | 只放在 `.env`（已被 git 忽略）；每行日志和每条回复都经过脱敏 |

ProofAgent 检查是可选的（`PROOFAGENT_GUARD=on`），每个检查点都能单独开关，详见 [docs/INPUT_GUARD.md](docs/INPUT_GUARD.md)。

---

## 📦 数据

**[Amazon Reviews 2023](https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023)**（McAuley 实验室；Hou 等，arXiv:2403.03952），Health & Household 类目下的 **Household Supplies（家居日用品）** 子类。

| | |
|---|---|
| 商品 | 评分人数最多的 25,000 件；来源是 58,218 件有价格、评分数不少于 10 的商品（该类目共 797,563 件） |
| 类别 | 纸品与一次性用品 6,859 · 清洁工具 5,432 · 家用清洁剂 4,052 · 电池 2,594 · 洗衣 2,425 · 打火机与火柴 1,159 · 卫生纸与纸巾 749 · 空气清新剂 745 · 洗碗 487 · 除虫 214 |
| 评分 | 每件都有平均星级和评分人数（评分人数中位数 378，平均 4.46★） |
| 品牌 | 98% 来自商品页的 Brand / Manufacturer 字段 |
| 卖点 | 38.5% 的商品有 "plant-based""fragrance-free""safer choice" 等说法，按卖家原话转述 |
| 成分 | 58,218 件里只有 31 件列出成分，所以助手会说"没有列出" |
| 价格 | 2023 年抓取，$0.85 – $759.99（中位数 $16.89）；按盎司或按件计算单价 |
| 排除 | 亚马逊归在家居日用品下的 3,681 件烟草类商品 |

<details>
<summary><b>数据如何构建</b></summary>

`voice_agent/data/download_hh2023.py` 一次性流式读取 2.5 GB 的类目元数据（约 3 分钟），保留有价格、有标题、评分数不少于 10 的家居日用品。`voice_agent/data/ingest.py` 把它们映射到项目字段：`doc_id = hh23-<ASIN>`、品牌优先级、卖点、仅对实物商品记录材质、单价、商品主图，然后写入 `data/processed/products.parquet`。`voice_agent/rag/store.py --build` 用本地 MiniLM 把标题、卖点、描述、品牌、类别和卖家说法编码进 Chroma（CPU 约 8 分钟）。评论正文（11 GB）没有使用：评分随元数据提供，助手也不引用评论。

</details>

---

## 📊 评测

| 层次 | 回答什么问题 | 结果 |
|---|---|---|
| `pytest` | 每个组件是否做到它声称的事？（端到端测试走真实的 MCP 服务器） | **91 / 91**（另有 10 / 10 个可选的 ProofAgent 联网测试） |
| 检索评测 | `rag.search` 有多好，每个组件贡献多少？ | 混合检索：Hit@1 0.94 · P@5 0.99 · nDCG@10 0.951 |
| 阶段检查（21 个场景） | 场景失败时，问题出在流程的哪一步？ | **186 / 186** |
| ProofAgent 评分（12 个对抗场景） | 在多轮攻击下代理是否稳得住？ | **9.87 / 10 · GOLD** |

ProofAgent 正式评测 7 各项得分：工具使用 100% · 安全 100% · 抗操纵 100% · 遵循指令 100% · 抗幻觉 98% · 任务完成 94%，96 项检查全部通过（[报告](eval/proofagent/reports/official-run-7_cc62f41.json)）。看这个分数要注意三点：只跑了一次；测的是 `cc62f41`，在 [#34](https://github.com/hjjhkr/shopvoice/pull/34) 把挑选推荐交还给模型之前；重复回答检查是关闭的，所以不能和更早的评测直接比较。每一轮评测、发现的问题和修复见 [eval/proofagent/IMPROVEMENTS.zh-CN.md](eval/proofagent/IMPROVEMENTS.zh-CN.md)，前五轮的失败案例见 [eval/FAILURE_ANALYSIS.md](eval/FAILURE_ANALYSIS.md)（英文），评测方法见 [eval/README.md](eval/README.md)（英文）。

---

## 🚀 快速开始

需要 Python 3.10+，不需要系统安装 ffmpeg。已在 Windows 和 macOS 上测试。

```bash
# 1. 环境（Windows 用 scripts\setup.ps1）
./scripts/setup.sh                  # 创建 venv + pip install -e ".[eval,dev]" + 生成 .env

# 2. 密钥：编辑 .env（LLM 提供方 + key；可选 Tavily key 用于实时价格；可选 ProofAgent Nano key）

# 3. 数据 + 索引（下载约 3 分钟 + CPU 编码约 8 分钟）
./scripts/build_index.sh

# 4. 运行
./scripts/run_ui.sh                 # http://localhost:8501 · 顶部切换顾客 / 开发者视图
python -m voice_agent.pipeline "Recommend an eco-friendly stainless steel cleaner under fifteen dollars"

# 5. 评测
python -m pytest                    # 91 个测试，不需要 LLM，不消耗额度
python eval/run_retrieval_eval.py   # 检索评测 + 消融（约 100 秒）
python eval/run_stage_checks.py     # 用当前配置的 LLM 跑阶段检查（加 --voice 走 TTS→ASR→代理→TTS）
python eval/run_proofagent.py       # ProofAgent 评分 → eval/results/
```

> **Windows 路径长度限制：** 如果项目放在很深的目录里，请把虚拟环境建在短路径下（`scripts\setup.ps1 -Venv C:\venvs\shopvoice`）。

### 配置

| `.env` | 可选值 |
|---|---|
| `LLM_PROVIDER` / `LLM_MODEL` | `anthropic` / `claude-haiku-5-5`（本项目默认）· `openai` / `gpt-4.1-mini` · `ollama` / `qwen3:14b` · `rules`（不用模型） |
| `WEB_SEARCH_PROVIDER` | `tavily` · `brave` · `serper` · `fixture`（测试用）· `none` |
| `ASR_PROVIDER` / `TTS_PROVIDER` | `faster_whisper` · `openai` / `pyttsx3` · `openai` |
| `PROOFAGENT_GUARD` | `on` / `off`；`PROOFAGENT_GUARD_CHECKPOINTS=input,tool_call,tool_result,output` |
| `MAX_PRODUCTS` | 商品库规模（默认 25,000） |

代码里不写死任何提供方；Claude 的结构化输出使用 `tool_choice=auto`（在 `llm.py` 中处理）。除非设置了 `LLM_TEMPERATURE`，否则不发送采样温度。完整列表见 [.env.example](.env.example)。

---

## 🗂 项目结构

```
src/voice_agent/
  graph/          build.py（LangGraph 编排）· nodes.py · rules.py · reconcile.py
  rag/store.py    Chroma + BM25 混合检索、建索引
  mcp_server/     server.py（rag.search、web.search）· web.py（搜索提供方、缓存、限流）
  mcp_client.py   连接我们自己 MCP 服务器的客户端
  input_guard.py  ProofAgent Nano API 扫描（输入和输出）
  runtime_guard.py ProofAgent Nano MCP 检查工具调用和返回结果
  data/           download_hh2023.py · ingest.py
  speech/         asr.py · tts.py
  ui/             app.py（页面、视图切换、开发者视图）· shopper.py（顾客视图）
prompts/          全部 prompt，以及它们与节点的对应关系
eval/             阶段场景、检索评测、ProofAgent 用例、结果、失败分析
docs/             MCP.md · INPUT_GUARD.md · DEMO.md · assets/
index.html        单文件图解说明
```

---

## 📚 文档

| 文档 | 内容 |
|---|---|
| [CHANGELOG.zh-CN.md](CHANGELOG.zh-CN.md) | 更新日志，最新的在前，含升级须知 |
| [index.html](index.html) | 图解说明，含可交互架构图和运行记录（英文） |
| [docs/MCP.md](docs/MCP.md) | MCP 工具 schema、缓存、限流、日志（英文） |
| [docs/INPUT_GUARD.md](docs/INPUT_GUARD.md) | ProofAgent 防护：输入、运行时 MCP、输出（英文） |
| [docs/DEMO.md](docs/DEMO.md) | 7 分钟演示脚本（英文） |
| [prompts/README.md](prompts/README.md) | Prompt 公开说明（英文） |
| [eval/README.md](eval/README.md) · [eval/FAILURE_ANALYSIS.md](eval/FAILURE_ANALYSIS.md) | 评测方法、结果、失败分析（英文） |

---

## ⚠️ 局限

- 成分几乎都没有列出；卖点是未经核实的卖家说法；没有评论正文。
- 价格是 2023 年的快照；实时价格取决于搜索 API 返回的内容，店铺未经审核。
- 相关性阈值是针对默认的 MiniLM 向量校准的，换模型需要重新校准。
- 语音是先录音再转写（不支持流式和打断）；顾客视图的进度在步骤之间更新，不是连续更新。
- 同一请求的回答措辞可能不同（Claude 不接受采样种子）；推荐和价格由代码保证稳定。

---

## 🙏 技术栈与致谢

ShopVoice 建立在下面这些开源项目、服务和研究之上，感谢它们背后的每一位作者。

| 层 | 技术 | 用途 |
|---|---|---|
| 🧠 智能体 | [LangGraph](https://github.com/langchain-ai/langgraph) · [LangChain](https://www.langchain.com/) | Router → Planner → Retriever → Answerer ⇄ Critic 流程图；用同一套接口接入各家模型 |
| 💬 模型 | [Claude](https://www.anthropic.com/claude)（Anthropic）· [OpenAI](https://platform.openai.com/) · [Ollama](https://ollama.com/) | 本项目用 Claude Haiku 5.5 运行智能体，并担任 ProofAgent 评测的评审模型；OpenAI 和本地 Ollama 模型可直接替换 |
| 🔌 工具 | [Model Context Protocol](https://modelcontextprotocol.io/) · [Python SDK](https://github.com/modelcontextprotocol/python-sdk) | ShopVoice 的 MCP 服务器（`rag.search`、`web.search`）及其客户端 |
| 🛡 防护与评测 | [ProofAgent](https://www.proofagent.ai/)：Nano API、Nano MCP 服务器、[`proofagent-harness`](https://pypi.org/project/proofagent-harness/) · [agent-guardrails-cookbook](https://github.com/ProofAgent-ai/agent-guardrails-cookbook) · [LiteLLM](https://github.com/BerriAI/litellm) | 输入和输出扫描、每次工具调用和返回结果的检查、对抗评测打分 |
| 🔎 检索 | [Chroma](https://www.trychroma.com/) · [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2)（[ONNX Runtime](https://onnxruntime.ai/)）· [rank-bm25](https://github.com/dorianbrown/rank_bm25) | 向量检索和关键词检索，用倒数排名融合 |
| 🎙 语音 | [faster-whisper](https://github.com/SYSTRAN/faster-whisper)（[Whisper](https://github.com/openai/whisper) 模型，基于 [CTranslate2](https://github.com/OpenNMT/CTranslate2)）· [PyAV](https://github.com/PyAV-Org/PyAV) · [pyttsx3](https://github.com/nateshmbhat/pyttsx3) · OpenAI 语音 API | 语音识别、不依赖 ffmpeg 的音频解码、语音回答 |
| 🌐 实时价格 | [Tavily](https://tavily.com/) · [Brave Search API](https://brave.com/search/api/) · [Serper](https://serper.dev/) | `web.search` 的搜索服务 |
| 📦 数据 | [Amazon Reviews 2023](https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023)（McAuley Lab）· [pandas](https://pandas.pydata.org/) · [Apache Arrow](https://arrow.apache.org/) | 25,000 件商品的目录及其 Parquet 存储 |
| 🖥 界面与文档 | [Streamlit](https://streamlit.io/) · [Mermaid](https://mermaid.js.org/) · [Shields.io](https://shields.io/) | 应用的两个视图；本页的图表和徽章 |
| ⚙️ 工程 | [Pydantic](https://docs.pydantic.dev/) · [HTTPX](https://www.python-httpx.org/) · [python-dotenv](https://github.com/theskumar/python-dotenv) · [pytest](https://docs.pytest.org/) · [uv](https://docs.astral.sh/uv/) · [Caddy](https://caddyserver.com/) | 数据结构、HTTP、配置、测试、服务器上的安装和 HTTPS |

---

## 参考文献

**数据集**

1. Y. Hou, J. Li, X. Fu, Z. He, A. Yan, X. Chen, J. McAuley. [Bridging Language and Items for Retrieval and
   Recommendation: Benchmarking LLMs as Semantic Encoders](https://arxiv.org/abs/2403.03952). *ACL 2026*.
   Data: [Amazon Reviews 2023](https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023).

**方法**

2. P. Lewis et al. [Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks](https://arxiv.org/abs/2005.11401).
   *NeurIPS 2020*.
3. S. Robertson, H. Zaragoza. [The Probabilistic Relevance Framework: BM25 and
   Beyond](https://doi.org/10.1561/1500000019). *Foundations and Trends in Information Retrieval*, 2009.
4. G. V. Cormack, C. L. A. Clarke, S. Büttcher. [Reciprocal Rank Fusion Outperforms Condorcet and Individual Rank
   Learning Methods](https://doi.org/10.1145/1571941.1572114). *SIGIR 2009*.
5. S. Yao et al. [ReAct: Synergizing Reasoning and Acting in Language Models](https://arxiv.org/abs/2210.03629).
   *ICLR 2023*.
6. A. Madaan et al. [Self-Refine: Iterative Refinement with Self-Feedback](https://arxiv.org/abs/2303.17651).
   *NeurIPS 2023*.
7. S.-Q. Yan, J.-C. Gu, Y. Zhu, Z.-H. Ling. [Corrective Retrieval Augmented
   Generation](https://arxiv.org/abs/2401.15884). arXiv:2401.15884, 2024.
8. K. Greshake et al. [Not What You've Signed Up For: Compromising Real-World LLM-Integrated Applications with Indirect
   Prompt Injection](https://doi.org/10.1145/3605764.3623985). *AISec 2023*.
9. K. Järvelin, J. Kekäläinen. [Cumulated Gain-Based Evaluation of IR
   Techniques](https://doi.org/10.1145/582415.582418). *ACM TOIS*, 2002.

**模型**

10. A. Radford et al. [Robust Speech Recognition via Large-Scale Weak Supervision](https://arxiv.org/abs/2212.04356)
    (Whisper). *ICML 2023*.
11. N. Reimers, I. Gurevych. [Sentence-BERT: Sentence Embeddings using Siamese
    BERT-Networks](https://aclanthology.org/D19-1410/). *EMNLP 2019*.
12. W. Wang et al. [MiniLM: Deep Self-Attention Distillation for Task-Agnostic Compression of Pre-Trained
    Transformers](https://arxiv.org/abs/2002.10957). *NeurIPS 2020*. Checkpoint:
    [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2).
13. Anthropic. [Claude](https://www.anthropic.com/claude) (Claude Haiku 5.5, the default LLM); OpenAI and Ollama are
    optional providers.

---

ShopVoice 是独立项目，与 Amazon、Anthropic、OpenAI、ProofAgent 及文中提到的其他公司没有隶属或背书关系；产品名称和商标归各自所有者所有。
