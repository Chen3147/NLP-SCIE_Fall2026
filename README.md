# 知伴 CampusStudy · 图书馆学习助手

SCIE @ SHU · NLP Fall 2026 · 第九组（Group 09）

学生可以直接说“帮我安排两小时的数据结构自习，我想坐在离辅导书最近的地方”。知伴根据选课和学习进度推荐知识点，查询教材与辅导书的位置，再推荐附近的空座。学生确认并通过模拟入馆验证后，系统才会分座。学生还可以查看讲义原文、做题和修正错题，下次自习时接着复习。

[图文演示](docs/知伴项目介绍.md) · [部署与排错](部署指南.txt) · [工具调用及多轮对话](docs/Agent课题验收.md) · [函数调用链](docs/知伴函数调用链速查.md) · [图书馆操作](图书馆使用说明.md)

## 运行环境

- 在 Windows x64、CPython 3.14.6 上验证，建议使用该版本。首次安装 Python 依赖需要联网。
- Web 服务只监听本机。使用浏览器即可操作，无需安装 Node.js、数据库服务或配置云端 API Key。
- 项目自带模拟学生、馆藏和课程数据。首次运行自动创建个人学习档案，不连接学校系统。请勿录入真实学生资料。
- 可先运行无模型版本，再安装 Ollama 验证模型选工具和混合检索。仓库未附模型权重、虚拟环境或离线依赖包。

## 快速启动

所有命令均在包含 `web_server.py` 的仓库根目录运行。Windows 下可直接运行 `.\Start-Windows.cmd --offline`，也可在 PowerShell 手动操作。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -X utf8 web_server.py --offline --port 8878
```

macOS 和 Linux 可参考以下命令。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -X utf8 web_server.py --offline --port 8878
```

访问 [http://127.0.0.1:8878/](http://127.0.0.1:8878/)，选择林晓，依次输入“三楼有座位吗”“那二楼呢”。第二次应回答二楼的空位数，且两次查询都不占座。无模型模式使用本地规则和 TF-IDF 讲义摘录。按 Ctrl+C 停止服务。

## 使用本地模型

安装并启动 [Ollama](https://ollama.com/download)。Windows 可双击 `Enable-AI-Windows.cmd` 准备模型，或手动执行下列命令。

```shell
ollama pull qwen3.5:2b-q4_K_M
ollama pull bge-m3
ollama list
```

确认两个模型均已安装，停止之前的离线服务，重新启动时去掉 `--offline`。Windows 使用以下命令，其他平台将解释器替换为 `.venv/bin/python`。

```powershell
.\.venv\Scripts\python.exe -X utf8 web_server.py --browser
```

模型接口默认为本机 11434 端口。`run_agent.py` 中的 `ollama` 字符串是本地兼容接口所需的占位值。页面显示本机 Qwen 时，打开“查看轨迹”可核对可选工具、模型给出的参数和程序实际执行的结果。若模型不可用，系统回退到本地规则。若仅缺少向量模型，则回退到 TF-IDF 检索。

## 一次完整演示

课题二的工具调用、多轮追问和异常处理，见 [Agent 课题验收与现场演示](docs/Agent课题验收.md)。要看真实选工具过程，请先确认页面显示本机 Qwen。连续输入“三楼有座位吗”“那二楼呢”，打开后一条的“查看轨迹”，可以对照上下文、可选工具、模型提交的参数和实际空位。

1. 选择第一位模拟学生和「数据结构」，输入「帮我安排两小时的数据结构自习，我想坐在离辅导书最近的地方」。看计划卡里的教材、辅导书、书架和推荐座位，点开座位图核对位置。
2. 点「确认选座并开始」，根据提示模拟刷脸入馆。也可以选「仅在线自习」，不占座。
3. 问「为什么 BFS 可以求最短路径，而 DFS 不行？」。点「查看原文」核对引用，点「查辅导书位置」查看书架和层号，回到讲解下点「来一道练习」。
4. 答错后再问同一个知识点，查看讲解如何结合上次的错误选项。点错题下的「换题再练」，或刷新后输入「复习薄弱知识点」，用另一道题检验理解。
5. 点「结束自习并总结」。可以从总结直接点「安排下一次自习」，或在「学习档案」里从历史记录点「继续这门课」。系统会按当前进度重新查书和座位，不会自动占座。需要离馆时另行验证，验证成功后释放座位。
6. 切换为第二名模拟学生，检查选课列表和薄弱项不同。选「计算机网络」后试问 TCP 三次握手，确认引用来自本课资料。

## 意图判断与程序校验

在线路径先调用 `intent.py`：它把最后一句话、上一轮问答、上次查询主题、待确认提议、当前自习和图书馆状态交给 `decision_prompt.py` 中的提示词。模型输出 `馆务/学习/闲聊/其他/不清楚`、是否依赖上文，以及对上一轮提议的回应。程序随后只做这些事：

- 校验输出形状和枚举；不合法或模型不可用时回退离线规则；
- 检查追问是否有可沿用的图书馆上下文。省略查询由模型改写，程序核对楼层、条件、书目和作者，不通过时用确定性的 `Topic.resolve()` 修复；
- 检查写操作是否由学生原话授权，模型改写的只读查询不能变成选座、换座或退座；
- 闲聊回复由模型写，不开放业务工具。模型选择的提议由程序变成一条只读查询，并再次检查只读属性；
- 回答中的楼层、人数、书架、设施和分配结果仍取自已登记的工具结果。

没有模型或模型请求失败时，`social_hint()`、`is_study()` 和 `Topic.resolve()` 作为兜底，页面轨迹显示“模型不可用，回退本地规则”。离线模式使用同一套规则。提示词是主要入口，规则只做兜底和校验。

## 课程资料和记忆

- 三门示例课及其馆藏关联在 `learning/courses.py`。自然语言处理资料在 `rag/documents/`，数据结构在 `rag/documents/ds/`，计算机网络在 `rag/documents/net/`。把对应课程的 UTF-8 Markdown、TXT 或带文本层的 PDF 放入相应目录，重启后索引。扫描 PDF 要先做 OCR。内置资料是自编讲义，查到实体馆藏不代表系统能读到书的全文。
- 检索按课程隔离。在线默认用 BGE-M3 稠密向量 + TF-IDF 稀疏混合检索，取 Top-3；离线或向量模型不可用时回退 TF-IDF。模型回答要求给出可核对的引文，引文校验不等于内容完全正确。
- 三门课有 16 个知识点、32 道题。每个知识点的基础题和 `rag/reinforcement.json` 中的巩固题根据最近一次已提交的作答交替出现。导入讲义不会自动生成题目。
- 每名学生只查和记录自己的课程。系统把作答关联到课程、知识点和本次自习。错题 10 分钟后到期，连续答对后的复习间隔为 1、3、7、14、30 天。支持手动修正和撤销。馆内模拟重放不会清除学习记录。

## 自动验收

先运行下面三条无模型测试。第一条覆盖意图校验、多轮对话、课程学习、权限和进出馆，后两条核对选座请求、馆藏及设施查询。测试使用模拟数据和临时目录。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 -m unittest evaluation.check_intent evaluation.check_dialogue evaluation.check_integration evaluation.check_visits
.\.venv\Scripts\python.exe -B -X utf8 evaluation/check_requests.py
.\.venv\Scripts\python.exe -B -X utf8 evaluation/check_directory.py
```

第一条应显示 `OK`，后两条应打印通过的检查数量。若要复测网页流程，需另装 Microsoft Edge 和 Playwright。脚本自动启动临时服务，截图和日志写入 `.tmp/`。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-ui.txt
.\.venv\Scripts\python.exe -B -X utf8 evaluation/check_ui.py
```

### 模型与个人记忆

启动 Ollama 并准备好 Qwen 后，运行以下命令。脚本创建独立的模拟馆和临时学生数据库，不需要提前启动网页服务。每次复测使用新的输出文件名。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 -m evaluation.check_coursework_evidence --output evaluation/coursework-new.json
```

检查正常查询是否使用 `get_library_status(floor=3)` 并按返回值作答，超时后是否停止重复执行并说明无法确认，以及重启后错题和修正是否改变推荐。只测记忆时可追加 `--memory-only`。参考[验收记录](evaluation/coursework-evidence.md)。

### 数据、题集与历史结果

| 内容 | 文件与复现入口 |
| --- | --- |
| 模拟图书馆 | [座位布局](data/library_seats.json)、[馆藏](data/catalog.json)、[设施](data/facilities.json)、[模拟学生](student_library.py) |
| 课程和练习 | [选课与题库关联](learning/courses.py)、[三门示例课的讲义](rag/documents)、[巩固题](rag/reinforcement.json) |
| 意图和多轮对话 | [题集](evaluation/intent_cases.json)、[评测脚本](evaluation/run_intent_evaluation.py)、[历史结果](evaluation/intent-evaluation.jsonl) |
| 40 道馆务留出题 | [冻结题集](evaluation/holdout.json)、[评分脚本](evaluation/run_holdout.py)、[模型调用记录](evaluation/holdout-intent-live.jsonl) |
| 课程问答 | [RAG 评测](evaluation/RAG评测.md)、[题集](evaluation/rag_cases.json)、[对比结果](evaluation/rag-comparison.json) |
| 复习调度 | [记忆仿真](evaluation/Memory测评.md)、[作答序列和结果](evaluation/memory-comparison.json) |

复测意图需要 Qwen，复测混合检索还需要 BGE-M3。最后一条记忆仿真无需模型，会重新生成 `evaluation/memory-comparison.json`。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 evaluation/run_intent_evaluation.py --output evaluation/intent-evaluation-new.jsonl
.\.venv\Scripts\python.exe -B -X utf8 evaluation/rag_comparison.py --output evaluation/rag-comparison-new.json
.\.venv\Scripts\python.exe -B -X utf8 evaluation/memory_comparison.py
```

历史结果基于固定题集，实际模型输出可能随模型版本和运行环境变化。短讲义没有触发滑动切分，现有实验不能判定最佳窗口或重叠长度。记忆仿真比较的是练习调度，不能直接推断真人学习效果。

## 本地数据

默认在 `user-data/` 中按学生保存 SQLite 学习记录。服务重启后，座位和入馆状态会重置，课程进度会保留。使用 `--data .tmp/demo` 可以隔离演示数据。请勿提交个人档案、密码、API Key、模型权重或本地运行日志。
