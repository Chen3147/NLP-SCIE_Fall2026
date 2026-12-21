# Group 07 · 数据结构课程答疑机器人

学生提问后，系统先在课程讲义中检索相关片段，再用 DeepSeek 根据材料回答。每条结论都能展开引用，查看 PDF 页码、分区、原文和原图。问题与课程无关或缺少必要条件时，系统可以拒答并说明原因。

**无需 API Key 即可验收检索功能。** 首次安装依赖和下载模型需要网络。建库完成后，可以离线检索、查看出处并运行测试。生成回答、自动读图和完整评测需要自备 DeepSeek API Key，会产生费用。

## 1. 快速启动

在包含 `app.py`、`requirements.txt` 和 `resource/` 的项目根目录打开终端。推荐使用 **64 位 Python 3.13**，本项目在 Windows、Python 3.13.7 和 CPU 上验证。无需安装 CUDA 或单独启动向量数据库。

### Windows（PowerShell）

先用 `python --version` 确认版本，然后运行：

```powershell
.\start.ps1
```

脚本创建本地虚拟环境、安装根目录依赖、在缺少 `.env` 时复制示例配置、在缺少索引文件时建库，最后启动 Streamlit。第一次加载中文模型需要一些时间。再次启动时沿用已有配置和索引。

如本机不允许运行脚本，或者希望逐步验收，可以手动运行：

```powershell
$env:PYTHONUTF8 = "1"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe rag.py ensure
.\.venv\Scripts\python.exe -m streamlit run app.py
```

只准备环境、不打开网页，可运行 `.\start.ps1 -SetupOnly`。运行下文的 `python` 命令前，可先执行 `.\.venv\Scripts\Activate.ps1`。如果不激活，请将 `python` 换成 `.\.venv\Scripts\python.exe`。

### macOS / Linux（终端）

以下命令使用 Python 3.13。若系统的 `python3` 已指向该版本，也可用它创建环境。

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
[ -f .env ] || cp .env.example .env
python rag.py ensure
python -m streamlit run app.py
```

打开终端显示的 Local URL，通常为 http://localhost:8501 。按 Ctrl+C 停止。修改配置后重启应用。

### 模型下载与密钥

- 默认使用 `BAAI/bge-small-zh-v1.5`。首次建库自动下载，无需 Embedding API。若无法访问模型站点，可将完整模型文件夹放在 `data/model/`，在 `.env` 设置 `EMBEDDING_MODEL_PATH=data/model`，再建库。只复制一个权重文件不够，还需分词器和模型配置。
- 要生成回答，在本机 `.env` 的 `DEEPSEEK_API_KEY=` 后填写自己的密钥。默认模型为 `deepseek-flash`。调用时会发送问题、入选的讲义片段和按需读取的图片。请勿提交密钥或将其粘贴到问答框。
- `.env.example` 不包含密钥。默认关闭网络重试和格式纠错，单次最多输出 768 个 token。若需要一次格式或引用纠错，可设置 `ANSWER_REPAIR_ATTEMPTS=1`，额外请求可能增加费用。

## 2. 教师验收

先在「知识库状态」确认 9 份 PDF、234 页和默认的 387 个片段。进入「课程答疑」，检索数量保持 5。无密钥时查看候选和出处即可，不会返回生成答案或执行拒答判断。

| 需不需要密钥 | 输入 | 检查点 |
|---|---|---|
| 不需要 | 单链表为什么只能单向遍历？ | 前 5 段中应有第 2 章《线性表》第 6 页第 1 分区，展开核对指针图 |
| 需要 | 栈和队列有什么区别？ | 对比后进先出与先进先出，展开引用核对 |
| 需要 | 明天上海的天气如何？ | 按默认配置应在生成前拒答 |
| 需要 | 没有给出树，请给出这棵树的中序遍历结果。 | 即使查到遍历方法，也应说明缺少树的结构 |
| 需要 | 编号为0442205864的图书，用折叠法的移位叠加和间界叠加得到的哈希地址分别是多少？ | 选择「自动」或「始终读取」，核对第 9 章第 10 页第 5 分区。10088 是中间和，最终地址为 0088、6092 |

「全部检索候选」和「答案引用」分别展示搜到的材料和实际使用的材料。对话记录仅用于回看，新问题不自动带上上一轮内容。自动读图先靠文本定位，再按问题和图片特征选择至多一个分区；始终读取默认最多两个，纯文字模式不发图。

### 无密钥测试

下列命令在已激活虚拟环境的项目根目录运行。建议先建库，否则两项依赖本地索引的网页测试会跳过。

```bash
python rag.py ensure
python rag.py search --question "单链表为什么只能单向遍历？"
python -m pytest -q
python benchmark.py --label offline
```

命令行搜索应显示候选原文、来源和相似度。离线基准用独立索引运行 20 道开发题，默认不会调用大模型。查看 `data/benchmarks/offline.json` 中的 `live_request_count`，应为 0。它衡量检索和材料保留情况，无法代表最终答案准确率。

### 默认参数与重建

| 参数 | 默认值 | 作用 |
|---|---|---|
| CHUNK_SIZE | 384 | 每个分区内的片段长度上限，按 BGE 的 token 计数 |
| CHUNK_OVERLAP | 32 | 同一分区需要继续切分时，两段共用的长度 |
| TOP_K | 5 | 取相似度最高的 5 段 |
| MIN_SIMILARITY | 0.55 | 新安装的 384 组演示门槛，适用于随附语料和默认检索设置 |

网页优先用 `data/index/calibration.json` 中与语料、模型、切分、重叠、K、流水线版本都匹配的校准结果，否则用 `.env` 的备用门槛。**已有用户请检查旧的 `MIN_SIMILARITY=0`，要复现默认演示请手动改为 0.55。** 启动脚本不会覆盖已有配置。最高分低于门槛时直接拒答，达到门槛就保留全部候选，避免误删排名较低的定义段。

`ensure` 只检查索引文件是否齐全。更换 PDF、向量模型、切分方式或遇到索引损坏时，运行 `python rag.py build --size 384` 强制重建。竖版课件按两列三行拆分，横版整页保留。更换其他版式前请先验证。

历史 128 组门槛为 0.58。如需复现该组，请改用 `python rag.py build --size 128`，并相应调整备用门槛。更换语料、模型或 K 后应重新校准。完整实验的 `report.py` 会按开发集表现选择配置，并更新默认索引及校准文件。

## 3. 查看报告与复现实验

无需重跑即可打开 [HTML 报告](REPORT.html)、[文字实验记录](benchmarks/full/README.md)、[图表专项实验](benchmarks/vision/README.md) 和 [报告图表与复现说明](course_report/README.md)。网页「实验结果」中的动态表格需要本机生成的评测文件，首次运行可能为空。

- [evaluation.jsonl](evaluation.jsonl) 有 60 道题，开发集 20 道（12 道可答、8 道应拒），测试集 40 道（28 道可答、12 道应拒）。参考答案由 AI 助手对照资料核验，未完成教师独立复评。
- 比较 128、384 两种片段上限，固定 K = 5、重叠 32 和同一套题。每组在开发集按 0.01 步长选择放行判断的 Macro-F1 最高值，并列选较低门槛。两组门槛不同，不能将回答差异全部归因于长度。
- 分区 Recall@5 统计指定出处的覆盖程度。答案准确率只统计可答题，误拒和生成失败算错。引用支持率检查已回答题的各条结论能否得到原文支持。正确拒答率与误拒率分别以应拒题、可答题为分母。评分请求失败单列。
- 历史完整评测早于图像功能。生成和辅助评分使用同一模型，结果不能当作人工成绩。可在 `human_review.csv` 填写 `human_correct`、`human_citation_supported`（0/1）和 `reviewer`，再运行 `python import_review.py` 单独汇总。

**以下是可选的在线实验，会产生 API 费用。** 首次验收不需要运行。轻量在线检查可用 `python benchmark.py --label smoke --live-limit 2`。重跑完整实验前请另存原有报告和评测记录，脚本会更新输出文件和默认索引。

```bash
python evaluate.py --workers 3
python report.py
```

评测保留断点，结果写入 `data/experiments/`、`data/evaluation_128.json` 和 `data/evaluation_384.json`。报告更新 `REPORT.html`、`benchmarks/full/` 和人工复核表。当前程序含按需读图，重跑成绩可能与历史文字实验不同。

## 4. 代码入口

| 路径 | 功能 |
|---|---|
| `app.py`、`start.ps1` | 网页入口与 Windows 启动脚本 |
| `rag.py` | 解析、建库、索引检查与命令行检索 |
| `course_rag/` | 配置、讲义处理、BGE 编码、FAISS 检索、原图读取、DeepSeek 调用与引用校验 |
| `resource/` | 课程 PDF |
| `benchmark.py`、`evaluate.py`、`report.py` | 轻量基准、完整评测、报告生成 |
| `benchmarks/`、`course_report/` | 实验数据、图表和复现脚本 |

---

This is the project repo for NLP FALL 2026 @SCIE @SHU.
