# sollus · 桌面伙伴 & 本地安全工具箱

> 一个桌面小宠物🐱，能够添加专属知识库，让ai变成你的形状😋。能够实时监测本机的网络服务和端口连接状态，支持本地ai连接和调用其他api。能够为你的桌面带来天气变化，会主动和你说话（要是惹她不开心了还会在你的桌面上留下’小纸条‘）🤯。为了丰富项目内容，程序内置了几个与安全相关的小工具。如果你想沉浸式对话，不如尝试一下我们的主界面功能😊（原生 PySide6 窗口，不需要浏览器）。

一个基于 Python + PySide6 的 Windows 桌面宠物项目：以手绘角色「sollus」为形象，提供桌宠互动、Live2D 皮套、天气特效、待办与记忆、独立聊天主界面，以及面向本地主机的安全/极客工具箱（网络采集、规则告警、隐写、插件与知识库）。

> 详细功能与交互说明见 [README_pet.md](README_pet.md)，产品规划见 [开发目标文档.md](开发目标文档.md)。

## 特性

- **桌面伙伴**：Q 版 / 立绘双形态 × 多表情，情绪优先的表情切换、拖拽、右键菜单、飘雪 / 天气特效、勿扰模式、桌面便签与信箱
- **Live2D 皮套**：单皮套分部件换表情（眉 / 眼 / 嘴 / 腮红叠加层）
- **AI 对话**：默认对接本地 llama.cpp（`127.0.0.1:8081`），也支持任意 OpenAI 兼容接口；独立聊天主界面（`main_ui.py`）含会话列表、背景、角色卡与长期记忆
- **本地安全 / 工具箱**（`toolkit/`）：主机与网络采集、规则引擎与告警中心、隐写与编码、知识库（FTS5 + SM-2）、编排器与插件 SDK、范围受控的演练引擎

## 目录结构

```
scene/
├── yiluo_pet2.py          桌宠主程序（入口）
├── main_ui.py             独立聊天主界面
├── chat_core.py           聊天主界面内核（数据读写 mainui_data/）
├── start_ai.py            本地 llama-server 启动器
├── toolkit.py             工具箱 CLI 入口
├── pet_*.py / puppet.py   桌宠各功能模块（记忆/待办/场景/陪伴/面板/皮套）
├── netguard*.py / cyber_panel.py / syspanel.py   采集与系统面板
├── toolkit/               工具箱包（路由/审计/规则/知识库/隐写/插件/UI）
├── assets/                运行时资源（立绘、表情、Live2D、UI 图标）
├── mainui_data/           聊天主界面数据（会话、记忆、背景、角色卡）
├── rules/default.yaml     安全中心告警规则
├── tests/                 unittest 测试套件
├── ai_config.example.json 本地 AI 配置模板
├── requirements.txt       Python 依赖
└── 启动桌宠.cmd            Windows 一键启动桌宠
```

## 快速开始

环境：Windows 10/11 + Python 3.10+（安装时勾选 "Add Python to PATH"）

**第 0 步：获取完整源码**（只需 `requirements.txt` 是跑不起来的，必须拿到整个仓库）
- 方式 A：Git 克隆 `git clone <仓库地址>` 后进入目录 `cd scene`
- 方式 B：GitHub 页面点「Code → Download ZIP」，下载后解压

```bat
:: 1. 安装依赖（不是下载 requirements.txt，而是用它来安装 Python 包）
pip install -r requirements.txt

:: 2. 配置本地 AI（可选，仅 AI 对话需要）
copy ai_config.example.json ai_config.json
:: 编辑 ai_config.json 的 llama_dir 为你的 llama.cpp 目录

:: 3. 启动桌宠
启动桌宠.cmd
:: 或命令行：pythonw yiluo_pet2.py
```

> 说明：本项目是 **Python** 程序，用 `pip` 装依赖，不是前端的 `npm`；`requirements.txt` 只是依赖清单，程序本体（`.py` 源码 + `assets/` 资源）都在仓库里，必须一起下载。仅桌宠界面/表情/待办等功能无需配置 AI，装完依赖直接双击 `启动桌宠.cmd` 即可运行；AI 对话才需要额外的本地 llama.cpp 或 OpenAI 兼容接口。

其他入口（命令行执行）：
- `python start_ai.py`：单独启动本地 llama.cpp 模型服务（需先配置 `ai_config.json`）
- `python main_ui.py`：单独打开独立聊天主界面
- `python toolkit.py`：工具箱命令行入口（如 `python toolkit.py run`）

> 启动桌宠.cmd 会优先使用 `D:\program\python\python\pythonw.exe`，若不存在则回退到 PATH 中的 `pythonw`。你也可以直接用 `pythonw yiluo_pet2.py` 或 `python yiluo_pet2.py` 启动。

## 运行测试

```bat
python -m unittest discover -s tests -v
```

## 隐私与数据

本仓库**不包含**任何个人对话记录、API Key 或运行态数据。以下文件由程序在运行时自动生成，已加入 [.gitignore](.gitignore)，请勿提交：

- `mainui_data/chats.json`、`memory.json`、`bg.json`、`providers.json`、`media/`：聊天会话、记忆、背景图、接口密钥与上传媒体（如需自定义接口，复制 `mainui_data/providers.json.example` 为 `providers.json`）
- `history.json`、`session.json`、`companion_state.json`、`todo.json`：桌宠对话与上下文
- `knowledge.db`、`audit.jsonl`、`*.log`、`reports/`、`extracted/`：知识库、审计与运行输出
- `ai_config.json`：含本机 llama.cpp 路径，请只提交脱敏后的 `ai_config.example.json`

## 免责声明

`toolkit/` 内的网络采集、隐写与演练模块仅用于**本机自建环境的安全研究、教学与防御验证**。请在授权范围内使用，勿用于任何未授权主机或网络。

## 许可

本项目采用 [MIT License](LICENSE)。
