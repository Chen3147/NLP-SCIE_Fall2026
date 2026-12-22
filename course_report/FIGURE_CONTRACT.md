# 逐图结论与证据映射

绘图后端固定为 Python / Matplotlib。导出统一为182.88 mm宽，最高92.71 mm；使用通用课程报告的8 pt常规字体与9 pt面板字母。详细图注、统计口径、图像处理范围分别见 `FIGURE_CAPTIONS.md`、`FIGURE_STYLE.md`。

| 图 | 核心结论与面板职责 | 图形类型 | 可追溯数据 |
| --- | --- | --- | --- |
| 1 | 从讲义、检索、整题准入到按需原图及引用校验，保留证据链；每个节点对应实际模块 | schematic-led composite | `course_rag/documents.py`、`retrieval.py`、`generation.py` |
| 2 | 切分长度的召回、辅助正确率、拒答表现分别观察；a/b/c各表示一个指标 | quantitative grid | `benchmarks/full/results.jsonl` → `fig02_quality.csv` |
| 3 | 评分消耗与生成消耗分开记录，生成耗时单独描述；a为累计成本，b为最终一次生成P50/P95 | quantitative grid | `benchmarks/full/summary.json`、`results.jsonl` → `fig03_cost.csv`、`fig03_latency.csv` |
| 4 | 证据可能在检索后被删除；a隔离候选到上下文的变化，b解释开发集准入阈值 | quantitative grid | `benchmarks/baseline.json`、`after.json`、完整开发集记录 → `fig04_context.csv`、`fig04_thresholds.csv` |
| 5 | 原图补充竖式中的数值和角色关系；a为原文，b/c为文字与图像输入的实际返回摘要 | image plate + qualitative comparison | 原始PDF、`benchmarks/vision/results.json`、`regression.json` → `fig05_case.csv` |

统计样本单位是问题，未把模型调用次数作为独立样本。图2的Wilson区间只描述既有逐题比例；重复种子与跨课程独立样本均未采集。图4的阈值曲线不使用测试标签。图5为一个已知诊断案例，不提供总体视觉准确率或显著性检验。

所有量化面板都保留CSV，输入文件哈希记入 `source_data/figure_manifest.json`。图5仅裁剪原始分区纵向42.5%–65%，无亮度、对比度、颜色或数字改写；图像像素属于源文档，独立数值标注属于回答摘要。原图没有物理尺度需求，不添加无意义的比例尺。

已在Python中逐图预览，检查坐标、面板字母、数值、图例和原图裁剪；导出后另检查PNG分辨率、PDF字体嵌入、SVG文本及合辑页数。机器核验见 `audit_figures.py`，记录保存于 `source_data/figure_audit.json`。
