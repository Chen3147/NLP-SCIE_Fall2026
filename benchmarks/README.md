# 轻量基准与证据过滤回归

2026-12-07，基线来自 `52a9c26` 的 `rag.py`。沿用原 `REPORT.html` 对开发集 q09 的诊断：单链表定义虽然排在前五，但相似度略低于 0.55，被逐片段过滤，导致误拒答。

本次保持 BGE-small-zh-v1.5、384-token 切分、32-token 重叠、top-k=5、语料、题集、提示词和 0.55 阈值不变。分别重建索引，387 个片段的元数据和 FAISS 文件逐字节相同；20 道开发集题的检索排名全部相同。阈值沿用原报告，没有重新调参，未运行独立测试集。

| 检查 | 改进前 | 改进后 |
| --- | ---: | ---: |
| 开发集检索题数 | 20 | 20 |
| 可回答题数 | 12 | 12 |
| 原文分区 Recall@5 | 100% | 100% |
| 生成前证据分区覆盖率 | 91.67% | 100% |
| q09 单链表问题 | 误拒答 | 回答并引用后继指针定义 |
| q41 天气问题 | 阈值拒答 | 阈值拒答 |
| 实际 DeepSeek 请求数 | 1 | 1 |
| API 总 token | 539 | 888 |
| 平均单题本地检索耗时 | 3.088 ms | 3.121 ms |

证据覆盖率按可回答题的标准分区计算，与现有 `evidence_recall` 定义一致；它衡量选入上下文的片段来自哪些标准分区，不证明片段语义完整。新策略在最高分通过阈值后保留全部 top-k 证据，因此 q09 的定义不再被过滤。

在线检查只用 q09 和 q41。q41 在生成前拒答，不产生 API 请求。两次实际生成累计 **1,427 token**，未调用评分模型。每次输出上限 384 token，候选证据最多五条、每条取前 240 字符、总计不超过 1,200 字符。改进后上下文包含更多证据，单次 token 因而增加。这里的两道题用于回归检查，不用于宣称整体答案准确率提升；原完整实验报告保留原样。

环境为 macOS ARM64、Python 3.14.6，依赖版本见 `requirements.txt`。本机默认多线程 native embedding 曾退出；设置 `OMP_NUM_THREADS=1`、`OPENBLAS_NUM_THREADS=1`、`VECLIB_MAXIMUM_THREADS=1`、`TOKENIZERS_PARALLELISM=false` 后完成前后两组测试。这些设置已放入本机被忽略的 `.env`。

复现改进版：

```bash
python -m pytest -q
python benchmark.py --label offline
python benchmark.py --label smoke --live-limit 2
```

第二条命令不调用任何付费 API；第三条显式允许最多两次请求，包含格式修复尝试。原始记录见 [baseline.json](baseline.json) 和 [after.json](after.json)，包含逐题命中、语料/题集哈希、实际答案、引用、token 和检索耗时。本机原始记录也保留在 `data/benchmarks`；`.env`、本地模型与索引不进入提交。
