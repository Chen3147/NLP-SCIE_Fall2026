# 基于 RAG 的《光电材料》课程答疑系统

Group 01 · NLP FALL 2026 · SCIE @ SHU

系统先检索课程证据，再按需生成带引用的回答。BGE 向量检索（FAISS）与 BM25 关键词检索各自排序，用 RRF 融合两路结果，再根据概念关系补查跨章证据。网页可以逐条展开证据，查看各路排名和补查过程。

**公开版可以直接验证检索，无需课程 PDF 或 API Key。** 小组整理的概念笔记和少量公式示例可生成 82 个测试片段。编号沿用原讲义的章、页和片段序号，便于检查跨章关联。示例模式不提供原页预览。报告中的实验使用完整的 480 个讲义片段，不能用示例得分替代原实验结果。

## 快速运行

在 Fork 中选择 `group-01`，或在课程仓库合并后选择 `Group-01`。以下命令从仓库根目录执行。参考环境为 macOS、Python 3.13、CPU。

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cd rag_project
python -m unittest discover
python ingest.py --sample
python verify_sample.py
python prompt_eval.py
python demo.py
```

Windows PowerShell 下，前两行可改用 `py -3.13 -m venv .venv` 和 `.\.venv\Scripts\Activate.ps1`。首次建索引需联网从 Hugging Face 下载 `BAAI/bge-small-zh-v1.5`，模型和索引保存在 `rag_project/artifacts/`。下载完成后可离线检索。若下载中断，请恢复连接后重跑 `python ingest.py --sample`。

打开终端显示的地址（通常为 http://127.0.0.1:8000/），确认页面显示“示例概念笔记 · 82 个片段”。选择任意示例，点击 **仅查讲义**，展开检索过程和证据。按 Ctrl+C 停止服务。

## 怎样核对结果

- `python -m unittest discover` 运行 10 项概念关系、证据和校订测试。
- `python verify_sample.py` 对首页三道题执行真实检索，检查结果中是否同时包含下表的两处证据，不限定排名。
- `python prompt_eval.py` 使用 8 组固定证据和预设回答，检查回答解析、引用及拒答逻辑。默认不请求模型，也不评估实时生成质量。

| 首页示例 | 应命中的证据编号 | 核对内容 |
| --- | --- | --- |
| 空间电荷区为什么会让 PN 结在光照下产生电压？ | `lecture-4:9:1`、`lecture-5:33:1` | 空间电荷区与光生电压 |
| 硅的禁带宽度为 1.2 eV，求本征吸收长波限。 | `lecture-1:23:1`、`lecture-5:3:1` | 禁带宽度与本征吸收阈值 |
| 陷阱效应怎样改变光电导弛豫？ | `lecture-3:44:1`、`lecture-5:22:1` | 陷阱对载流子的影响与光电导弛豫 |

## 可选功能

**生成解答**　可在网页设置中输入自己的 DeepSeek API Key，或在启动服务前设置环境变量 `DEEPSEEK_API_KEY`。若账号使用其他模型，可通过 `DEEPSEEK_MODEL` 指定模型名（默认 `deepseek-flash`）。点击“生成解答”会向 DeepSeek 发送问题和相关证据，可能产生费用。请勿提交密钥或输入敏感内容。

**完整讲义模式**　仅适用于持有同版课程资料的用户。请在仓库根目录的 `光电材料/` 下放置 `第一章.pdf` 至 `第六章.pdf`，安装 Poppler 并确保终端可调用 `pdftotext` 和 `pdftoppm`。在 `rag_project/` 下运行 `python ingest.py`，再重启 `python demo.py`。人工校订和证据定位依赖原版页码与正文，其他版本需重新核对。重新运行 `python ingest.py --sample` 并重启服务可切回示例。

## 代码导航

- `sample.py`、`lecture_concepts.json` 提供公开示例，`ingest.py`、`embedding.py` 负责建索引。
- `retrieval.py`、`lecture_concepts.py` 负责混合检索与知识树补查，`lecture_corrections.py` 负责完整讲义校订。
- `qa.py`、`prompt.txt`、`model_api.py` 负责组装提示词、调用模型及校验引用。
- `demo.py`、`demo_web/` 提供本地服务和网页。数学排版使用 KaTeX，许可文件随前端资源提供。
- `evaluate.py` 和 `benchmark_ppt.py` 用于完整实验，分别依赖原习题资料和完整讲义索引。公开示例验证无需运行这两项。

---

This is the project repo for NLP FALL 2026 @SCIE @SHU.
