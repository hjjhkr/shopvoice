# 更新日志

[English](CHANGELOG.md) · **简体中文**

ShopVoice 的改动记录，最新的在最前面。每条都附有对应的 Pull Request。

---

## 2026-11-29 · 实时价格不再错配到捆绑装

Pull Request [#9](https://github.com/hjjhkr/shopvoice/pull/9)。

### 修复

- **实时价格配到了错误的商品上。**
  - 问 Tide PODS Spring Meadow 81 颗的当前价格时，Walmart 的价格被配到了一个捆绑装上：Tide PODS 81 颗加 Bounce 烘干纸 120 张。
  - 原来的匹配只检查网页标题里的词是否都出现在商品库标题里，而捆绑装的标题包含了单品标题的全部用词。
  - 同一次运行里，112 颗装还被算成了 81 颗那件商品的另一家报价。
- **现在，如果两边标题都写了包装数量**（count、ct、pack、loads、rolls 等），数量必须一致才能匹配。
  - "8 Family Rolls = 20 Regular Rolls" 按 8 算，"81-load" 和 "81 Count" 算相同。
  - 商品编号匹配、以及标题里没写数量的情况，仍按原来的方式匹配。
  - 网页上包装数量写法不同的商品不会再被匹配，这时智能体会说没有匹配到实时价格：给错价格比不给更糟。

### 测试

91 个通过（另有 10 个需手动开启的 ProofAgent 实时测试）。新增 1 个用真实标题写的回归测试。

---

## 2026-11-28 · 顾客视图、运行中切换视图、中英双语文档

Pull Request [#7](https://github.com/hjjhkr/shopvoice/pull/7)。

### 新增

- **顾客视图**（`src/voice_agent/ui/shopper.py`）。同一个页面的顾客版呈现，在页面顶部切换（🛍 Shopper view /
  🛠 Developer view）。同一个服务、同一段对话，只是渲染方式不同。
  - **等待时：**
    - 立即回应"收到，稍等一下"；
    - 显示 理解 · 检索 · 比较 · 回复 四个阶段的进度清单，带滚动的进度条；
    - 每完成一步就给一句中间回复，比如"正在找 15 美元以内、最好环保的不锈钢清洁剂"、"找到 6 个合适的"，并附商品小图预览。
  - **最终回答：**
    - 口播摘要配音频；
    - 商品卡片：商品图、价格、星级和评分人数、"商品页写着…"的卖点、实时价格、商品链接；
    - "Good to know"注意事项；
    - 快捷追问按钮。
  - **不给顾客看的内容：** 文档编号、工具名、防护类别。请求被拦截时，顾客看到的是友好的提示；具体是哪个检查拦下的，只在开发者视图里显示。
- **运行途中切换视图**（`src/voice_agent/ui/live.py`）。
  - 请求改在后台线程运行，每一步都记录下来。
  - 两个视图每秒两次从这份记录重绘（`st.fragment(run_every=0.5)`）。
  - 运行途中切换视图不会再中断请求：开发者视图显示实时流水线和步骤卡片，顾客视图显示进度气泡。
  - 运行期间两个视图的输入框都会锁住，结束后自动解锁。
- **商品图片。** 商品库新增每件商品的主图链接（`image` 字段，覆盖 100%），顾客视图的卡片会显示，`rag.search` 也会返回。
- **中英双语 README。** `README.md`（英文）和 `README.zh-CN.md`（中文）各有 5 张 Mermaid 流程图：
  - 整体架构；
  - 一次请求的完整流程；
  - 智能体 RAG；
  - 防护层级；
  - 顾客视图的等待流程。
- **本更新日志。**

### 改动

- **误报显示为"✓ flagged, restored"，不再是"!"。**
  - ProofAgent 经常把公开的商品数据当成个人信息遮掉，比如把商品链接当成 URL、把商品编号当成订单号或会员号。ShopVoice 会把这些还原。
  - 如果全部还原、没有任何内容被改动，Retriever 和 Output guard 两步会显示绿色的"✓ flagged, restored"，检查表里是 PASSED。
  - 真正需要遮挡的内容（比如人名、商品摘要里的邮箱）仍会显示"sanitised"，并列出被遮掉的具体内容。
- **防护回复改成面向顾客的措辞。** 拦截、人工审核、出错三种回复都重写了。ProofAgent 因"混合化学品"拦截（类别 `cbrne`）时，会给出化学品安全提示。
- **文档。**
  - `docs/DEMO.md` 改为按两个视图讲解演示流程。
  - `docs/MCP.md` 补充了 ProofAgent 的 MCP 服务器，作为第二个 MCP 服务器。
  - 展示页 `index.html` 显示 10 层防护和输出检查这一步，并重新录制了演示记录。
- **Streamlit 弃用参数。** 用 `width` 替换 `use_container_width`，日志里不再刷屏警告。

### 修复

- **输出检查把商品链接弄坏。** ProofAgent 把商品链接里的商品编号（`amazon.com/dp/B0912ZQLD5`）当成订单号遮掉了，之前没有还原。现在这次运行用到的商品编号、SKU 和链接都算公开商品数据，会被还原。
- **README 里过时的说法：**
  - "temperature 为 0"：其实默认不发送温度参数；
  - "保留最近 4 轮对话"：实际会话保留最近 12 轮，Router 读取最近 8 轮；
  - 界面说明里的旧表格列名。

### 测试

90 个通过（另有 10 个需手动开启的 ProofAgent 实时测试）。新增：顾客视图辅助函数 3 个、后台运行 2 个、遮挡还原 2 个。

---

## 2026-11-27 · ProofAgent 覆盖输入、运行中（MCP）和输出

Pull Request [#6](https://github.com/hjjhkr/shopvoice/pull/6)。采用 ProofAgent 推荐的"混合"生产部署方式：智能体的输入和输出用它的 API 检查，运行过程中用它的 MCP 服务器检查。所有检查都由我们的代码主动调用，提示词注入无法跳过任何一个。

### 新增

- **运行中检查（MCP）。** `runtime_guard.GuardedToolClient` 包裹了商品检索的 MCP 客户端。
  - 每次调用 `rag.search` / `web.search` 之前先调用 ProofAgent 的 MCP 工具 `check_tool_call`，之后调用 `check_tool_result`，通过与 `https://nano.proofagent.ai/mcp` 的持久会话进行。
  - 被拦截的调用不会执行。
  - 一批结果被拦截时，会逐条重新检查，干净的结果保留，只扣下有问题的那条。
  - Nano 一次大约只读 6,000 个字符，所以发送的是模型实际读到的文本，并切成每块不超过 5,000 字符。
- **输出检查（API）。** 在 TTS 之前新增 `output_guard` 节点，扫描最终回复（`POST /v1/scan`，direction 为 `output`）。
  - BLOCK 或 REVIEW：回复被扣下，换成安全的回复。
  - MASK：使用遮挡后的文本。
  - 固定措辞的回复不发送检查。
- **`PROOFAGENT_GUARD_CHECKPOINTS`** 可以选择启用四项检查中的哪几项（`input,tool_call,tool_result,output`）。
- **开发者视图新增：**
  - Output guard 步骤；
  - Retriever 卡片里的 ProofAgent MCP 检查表；
  - 三层 ProofAgent 检查各自的检查表行；
  - 页头显示剩余的免费调用次数。

### 改动

- **公开商品数据被遮挡后会还原：** 链接、文档编号、价格、商品标题和品牌。品牌只有在被遮挡的词连同前后词能拼出完整的商品库品牌名时才还原，所以真实人名仍保持遮挡。
- **测试和评测脚本默认 `PROOFAGENT_GUARD=off`**，不消耗免费额度。

### 测试

83 个通过（新增 6 个，使用模拟的 ProofAgent）。10 个 Nano 实时测试全部通过。

---

## 2026-11-27 · 商品库换成 Amazon Reviews 2023 家居用品

Pull Request [#5](https://github.com/hjjhkr/shopvoice/pull/5)。课程现在允许使用其他数据集。原来的商品库（Amazon Product Dataset 2020）67% 是玩具，没有评分、品牌和成分；连作业要求里的例子"15 美元以内的环保不锈钢清洁剂"都只能回答"没有匹配"。

### 数据

- **下载**（`download_hh2023`）：
  - 流式读取 Health & Household 元数据（2.5 GB）；
  - 保留有价格、且至少 10 个评分的家居用品（797,563 件中的 58,218 件）；
  - 为评分人数最多的 25,000 件建立索引；
  - 排除烟草类商品。
- **每件商品现在都有：**
  - 平均评分和评分人数；
  - 品牌，98% 的商品有，来自 Brand / Manufacturer 字段；
  - 商品页上的卖点，比如"plant-based"、"fragrance-free"，作为卖家描述保留；
  - 材质，只针对实物商品；
  - 每盎司或每件的单价。

### 智能体

- **提示词和最终整理：**
  - 引用评分时同时给出评分人数；
  - 不声称引用了评论内容；
  - 卖点注明来自商品页；
  - 价格是 2023 年的快照。
- **Critic：** 回答里说的评分必须和证据一致，并禁止编造评论内容。
- **Router：**
  - 商品清洁的表面（如"不锈钢清洁剂"）不算材质；
  - 所有商品类请求都走商品库检索，所以问笔记本电脑会回答"商品库里没有"，而不是"超出范围"；
  - 与购物无关的请求给通用回复。
- **RAG：** 过滤后剩余不超过 1,500 件商品时，每一件都按相似度打分。强 / 弱匹配的判定标准在重写后的 65 条查询评测上重新校准。
- **输入检查：** ProofAgent 把商品库品牌名当成人名遮掉时，会被还原。

### 评测

Claude Haiku 5.5，网页搜索用固定样例数据，关闭 ProofAgent 检查：

| 检查 | 结果 |
|---|---|
| 测试 | 76/76，另有 10/10 ProofAgent 实时测试 |
| 阶段检查（21 个场景） | 186/186 |
| 检索：按商品名查找 | Hit@1 0.94 |
| 检索：按属性查找 | P@5 0.99 |
| 误匹配 | 10 条里 1 条 |
| ProofAgent 第 5 次评测 | 9.39/10，SILVER |

陷阱用例、场景、网页样例数据和文档都针对新商品库重写了。

---

## 更早

| 日期 | Pull Request | 改动 |
|---|---|---|
| 2026-11-22 | [#4](https://github.com/hjjhkr/shopvoice/pull/4) | README 的架构图加入 ProofAgent Nano 输入检查 |
| 2026-11-22 | [#3](https://github.com/hjjhkr/shopvoice/pull/3) | 在 Router 之前加入 ProofAgent Nano 输入检查（`input_guard` 节点，检查失败时默认拒绝） |
| 2026-11-20 | [#2](https://github.com/hjjhkr/shopvoice/pull/2) | 检索评测（65 条查询）和消融实验：dense、BM25、hybrid RRF、hybrid 加重排 |
| 2026-11-19 | [#1](https://github.com/hjjhkr/shopvoice/pull/1) | 在 macOS 上验证安装；修复 macOS 上的语音回复音频 |
| 2026-11-19 | — | 第一版：LangGraph 语音流水线、MCP 服务器（`rag.search`、`web.search`）、Streamlit 界面、ProofAgent 和阶段级评测 |

---

## 升级须知

拉取这些改动后：

1. **重新生成商品库文件**（约 1 分钟，向量索引不用重建）。这一步会加上顾客视图要用的 `image` 字段。

   ```bash
   python -m voice_agent.data.ingest
   ```

2. **ProofAgent 检查（可选）。** 在自己的 `.env` 里设置 `PROOFAGENT_GUARD=on` 和 `PROOFAGENT_NANO_KEY`（参考 `.env.example`）。不要提交 `.env`。
3. **启动界面的方式不变**（`scripts/run_ui`）。默认打开顾客视图，点页面顶部的开关切换到开发者视图。
