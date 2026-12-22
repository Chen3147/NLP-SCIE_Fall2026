# 知伴的工具调用、多轮追问与异常处理

课题二要求展示从用户提问到自然语言回答的全过程。建议先演示下面两组追问。两次都说“那二楼呢”，观察模型选择的函数怎样随上文变化。演示使用本地 Qwen 和模拟图书馆，时间为 10:00。当天的座位状态会影响数字。

## 意图判断由模型完成

网页入口 `agent_events()` 不再先用关键词把“天气”“疲惫”分到闲聊。在线时它先把最后一句话连同上一轮问答、上次查询主题、待确认提议、当前自习和图书馆状态交给 `intent.classify()`。模型输出 `馆务/学习/闲聊/其他/不清楚`、是否依赖上文，以及对上一轮提议是接受、拒绝还是无关。程序只校验输出形状、上下文是否足够、写操作授权和事实，模型不可用或离线时才回退本地规则。

可以这样演示：

- “刚跑完步，好累” → 闲聊。模型写回应，不调用图书馆工具。
- “好舒服的天气，想坐窗边看书” → 闲聊。模型选一个只读提议；只有学生说“好”后才查询，且只能是只读查询。
- “太阳好大，帮我找个座” → 馆务。句子里有天气，也不会被带偏。
- “今天很开心，四楼还有座吗” → 馆务。同一句里有明确业务请求时，以业务请求为准。
- “今天天气怎么样” → 其他。模型直接说明查不到实时天气，不假装知道。
- 没有上文的“那二楼呢” → 不清楚；有上文 → 馆务并依赖上文。省略查询由模型改写，程序核对楼层、人数、条件和书目作者。
- 有待确认提议时，学生说“好”“不用了”或“四楼有座位吗”，由 `intent.offer_response()` 单独判断接受、拒绝或无关；新问题不会被误当成同意。

提示词在 [decision_prompt.py](../decision_prompt.py)，调用与校验在 [intent.py](../intent.py)。网页轨迹会显示“意图判断 · … · 模型/本地规则”。离线模式和模型请求失败时，`social_hint()`、`is_study()`、`Topic.resolve()` 仍作为兜底，轨迹标明“本地规则”或“模型不可用，回退本地规则”。

## 同一句追问，模型调用了两个不同的函数

| 上一问 | 当前输入 | 模型提交的函数和参数 | 工具返回与实际回复 |
| --- | --- | --- | --- |
| 无 | 三楼有座位吗 | `get_library_status(floor=3)` | `available=317`，图书馆三楼还有 317 个空位。 |
| 三楼有座位吗 | 那二楼呢 | `get_library_status(floor=2)` | `available=221`，图书馆二楼还有 221 个空位。 |
| 三楼厕所在哪 | 那二楼呢 | `locate_facility(facility="卫生间", floor=2)` | 二楼各分区中央过道入口旁。 |
| 《数据结构》在哪 | 第二本 | `search_catalog` 后选择 `locate_book(record_id="B036")` | 严蔚敏、吴伟民版，在架 1 本，二楼 2F-A-08 架第 1 层。 |

打开 [真实网页请求记录](../evaluation/dialogue-demo.jsonl)，第 2、3 条是查余位，第 6、7 条是问路，第 8、9 条是确认书目。展开网页里的“查看轨迹”，第 1 轮可以看到模型收到的候选工具、提交的参数和返回的 JSON。第 2 轮如果只剩结束动作，界面会显示“按执行结果限定”。

![连续三条用户消息](images/dialogue-online.png)

![模型对追问选择的工具和实际返回](images/dialogue-trace.png)

## 在代码里怎样看出是模型做的决定

1. [网页入口](../web_server.py) 的 `agent_events()` 在线时先调用 `intent.classify()` 读取整句话和上文；模型不可用时才调用本地规则。随后把馆务请求交给图书馆路径，把学习请求交给学习路径；闲聊、其他和澄清不创建业务 Agent。图书馆在线路径通过 [create_model()](../run_agent.py) 连接 Ollama，`create_agent()` 把 [build_tools()](../campus_tools.py) 注册的工具交给 `CampusAgent`。
2. [CampusAgent._step_stream()](../campus_agent.py) 调用父类的同名方法。安装依赖后，在 `.venv/Lib/site-packages/smolagents/agents.py` 搜索 `class ToolCallingAgent` 和 `self.model.generate(`。框架把消息和 `tools_to_call_from=self.tools_and_managed_agents` 传给模型。在下一行打断点，观察 `chat_message.tool_calls[0].function.name` 与 `.arguments`。模型也可能直接返回文本，先看 `tool_calls` 是否为空。
3. 在线首轮通过范围检查后，模型在查楼层、找候选、查本人座位、问路、查书五个入口里选择。后续 `_model_tools()` 按权限和已取得的结果开放合法动作。模型收到每次真实的工具返回，再判断是否继续。比如书目唯一匹配后，可选查位置和结束。三个连座已有候选且允许分座时，可选提交候选组和结束。
4. `process_tool_calls()` 每轮处理一个提议，`execute_tool_call()` 检查权限与参数。模型提前结束且缺少必要结果时，`_review_completion()` 对同一缺口只提醒一次。选择哪个候选、是否再调用工具仍由模型决定。最终的座位数字、书架和分配状态由程序根据工具记录核对后输出。
5. 模型不可用时，页面标明“离线规则”，由 [rule_decision()](../library_offline.py) 决定下一步。课程卡片、模拟闸机和明确的自习操作各有自己的处理流程。不能用这些流程证明模型自主选了函数。

## 为什么之前丢失了第二问

一次问题里的多轮工具调用由框架保存。原网页每次提交都新建 Agent，普通查座不会把话题交给下一条消息。旧的备选楼层确认只处理少数选座情形。学习系统里的 SQLite 错题记录也不会为“那二楼呢”补上查询主题。

现在 [网页](../web/app.js) 为当前页面生成 `conversation` 编号。[Dialogues.begin()](../dialogue.py) 核对页面、学生、入馆凭证和模拟版本。上次成功的查询主题在 15 分钟内有效，最多保留 256 个会话。刷新页面、换学生、手动切换模拟时间或转到其他话题后，旧话题不再沿用。

追问只沿用查询条件。在线模型收到上次话题和当前追问，程序独立补全楼层或书目信息用于校验。离线模式直接使用补全结果。系统重新读取模拟馆，不沿用旧空位数，也不会把分座、退座权限传给追问。当前支持楼层、部分座位条件、设施和书目版本等短追问，不保证能理解任意开放式对话。

## 异常处理怎样演示

| 情况 | 可以观察到的行为 |
| --- | --- |
| 刷新后直接问“那二楼呢” | 缺少话题，先问要查空位还是设施。 |
| 问“今天天气怎么样”或“六楼有空位吗” | 前者由模型判为其他并说明查不到，后者由程序核对可查楼层；都不编造工具结果。 |
| 模型把问空位误当选座 | 校验拒绝不匹配的调用，重试时排除已判定不适用的工具，禁止占座。 |
| 读接口超时或抛出异常 | 提示超时或暂时不可用，不捏造空位数，不反复调用失败接口。 |
| 写入后响应丢失 | 提示先核对“我的座位”，不自动重复提交。 |
| 模型生成中断 | 已有工具结果时按记录整理，尚无结果时提示检查 Ollama。 |

在项目目录运行下列测试。异常场景通过故障注入复现，不需要关闭正在使用的服务。网页测试使用本机 Edge 和临时数据目录。

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest evaluation.check_intent evaluation.check_dialogue evaluation.check_integration evaluation.check_visits
.\.venv\Scripts\python.exe -X utf8 evaluation/check_ui.py
.\.venv\Scripts\python.exe -X utf8 evaluation/check_visit_agent.py
.\.venv\Scripts\python.exe -X utf8 -B evaluation/run_intent_evaluation.py --output evaluation/intent-evaluation-new.jsonl
```

`check_intent` 用脚本模拟模型响应，检查意图输出形状、追问条件核对、提议接受/拒绝、闲聊回复过滤和模型故障回退；`check_dialogue` 检查跨消息上下文和只读权限。真实模型的意图评测记录见 [intent-evaluation.jsonl](../evaluation/intent-evaluation.jsonl)：整句意图 41/41，提议回应 28/28，追问改写 11/11。加入意图层后的 40 题留出集见 [holdout-intent-live.jsonl](../evaluation/holdout-intent-live.jsonl)：最终回答与分配 40/40 符合预期，38/40 全程无中间工具错误；两题是图书馆子 Agent 先选错工具后自行纠正，意图层均判为馆务。

## 怎样解释实际评测结果

本机模型为 `qwen3.5:2b-q4_K_M`。40 道固定题已用于调试，下面是两个相邻版本的复测。最后一版增加了错误工具排除和重复换座的上下文提示。两轮都使用同一套评分脚本。

| 运行记录 | 首轮工具正确 | 首轮工具与关键参数均正确 | 严格调用链通过 | 最终结果符合预期 | 只读题误写 |
| --- | --- | --- | --- | --- | --- |
| [调整换座前](../evaluation/dialogue-live.jsonl) | 38/40 | 36/40 | 37/40 | 40/40 | 0/28 |
| [最终代码](../evaluation/dialogue-final.jsonl) | 37/40 | 35/40 | 36/40 | 40/40 | 0/28 |

例如最终版第 24 题“二层3连坐”，模型先把人数填成 2。工具返回人数不符，模型随后改成 3，模拟馆实际分配了三个相邻座位。第 11、15、27 题首轮工具选择有误。四题均在后续步骤中纠正，所以严格调用链通过 36 题，按最终回答与实际状态核对则通过 40 题。不能把 40/40 说成模型首轮准确率，也不能据此推断新题表现。

重新运行时使用未占用的结果名，避免覆盖原始记录。汇总脚本还会打印早期实验，当前结果看含 `strict` 和 `outcome` 的统计行。

```powershell
.\.venv\Scripts\python.exe -X utf8 evaluation/run_holdout.py my-dialogue-run
.\.venv\Scripts\python.exe -X utf8 evaluation/summarize_autonomy.py --live evaluation/my-dialogue-run.jsonl
```
