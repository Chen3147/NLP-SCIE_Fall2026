# Memory · 智能英语单词复习助手

自然语言处理课程项目 · 第 04 组

Memory 用 SQLite 保存各学习档案的词汇记忆和答题记录，并据此安排复习。系统提供英译中、中译英和拼写测试、记忆纠正、智能学习助手及有记忆与无记忆的对比实验。

## 安装与运行

推荐 Windows x64 和 Python 3.12 或 3.13。进入包含本文件的项目目录，在 PowerShell 执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```

打开浏览器访问 http://127.0.0.1:8501。首次运行会从示例词库初始化数据库。关闭终端或按 Ctrl+C 可停止程序。

桌面版需要 Windows 的 Microsoft Edge WebView2 Runtime。执行 `.\.venv\Scripts\python.exe -m pip install -r requirements-desktop.txt` 后双击 `Memory.cmd`。

## 智能学习助手

基础复习、记忆管理和对比实验可直接运行。使用模型生成出题、例句、错题讲解和逐词反馈时，可选择以下配置方式：

- 本地模型。联网运行 `powershell -NoProfile -ExecutionPolicy Bypass -File ".\安装本地模型.ps1"`，下载通义千问模型和推理组件。安装后在「系统设置」测试本地模型。模型文件保存在 `models/`。
- 自定义模型服务。在「系统设置」填写兼容接口的 HTTPS 地址、模型标识和访问密钥。也可在本地复制 `.env.example` 为 `.env` 后填写。访问密钥请只留在本机。

## 功能演示

1. 在「单词学习」练习并故意答错一道题。打开「记忆管理」查看对错次数、掌握度和下次复习日期。重新启动程序，在原档案和词书中查看记录。
2. 在「智能复习」开始一轮到期词练习。也可在「记忆管理」调低某词掌握度，查看复习日期是否更新。
3. 在「智能学习助手」选择错题讲解，查看目标词和误选对应的词。进入「学习反馈」点击「生成」，查看当前词书的学习概览、重点词和逐词讲解。
4. 用新建档案和默认词库进行「对比实验」。完成十题前测后，核对两张十词背诵表。有记忆组优先复习错词，无记忆组选取无学习痕迹的新词。分别完成两组后测，可导出 CSV。

## 测试与示例数据

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

测试使用独立数据库，覆盖记忆更新、答题去重、词书隔离、出题、学习反馈和实验流程。模型接口相关自动化测试使用模拟响应。可在界面测试实际连接与生成。

- `data/vocabulary.csv` 包含 72 个默认示例词。
- `data/wordbooks/` 包含四级、六级和通信专业科技英语的导入示例。
- `core/` 包含存储、复习调度、题目和实验逻辑。
- `views/` 包含界面和智能助手。
- `tests/` 包含自动化测试。
