# AI 综合自动化办公助手

面向本地办公的对话工作台。助手可以拆解复合请求，读取 MySQL 调研批次、在对话中绘制 ECharts 图表，并用同一批数据生成可下载的 Word、Excel 和 PNG。侧栏可管理报告、知识库和授权数据导入。

## 技术栈与架构

Python 3.12、HTML/CSS/JavaScript、Apache ECharts 6.1.0、MySQL 8.4、SQLite、openpyxl、python-docx、Pillow，以及可选的 Docker Desktop、Dify 1.20 和 MCP stdio。

```mermaid
flowchart LR
    Web[网页工作台] --> Router[Python 统一调度]
    MCP[CLI / MCP] --> Router
    Dify[Dify 工作流] --> Router
    Router --> MySQL[MySQL 批次查询]
    Router --> Reports[Python 报告 API]
    Router --> Local[本地知识检索 / 社媒快照 / SQLite]
    Dify --> RAG[Dify 知识库]
    Dify --> Reports
```

网页工作台只监听本机回环地址。Dify 知识库与网页本地知识库分别管理。详见[系统架构与验收](系统架构与验收.md)。

## 核心功能

| 功能 | 使用方式 |
| --- | --- |
| 数据分析与报告 | 输入「查询 MySQL 当前批次，分析份额并画图，最后生成 Word 和 Excel 报告」，查看阶段进度、图表和附件。 |
| 竞品分析 | 输入「查看人形机器人竞品调研」，查看已有报告、证据与来源。 |
| 知识库 | 上传获准使用的 UTF-8 Markdown 或 TXT，再在对话中检索。答案带文件与行号引用。 |
| 自媒体 | 输入「分析自媒体爆款」查看 Bluesky 官方账号快照分析。小红书与抖音支持授权 CSV/XLSX 导入。 |
| 学习与面试 | 输入「开始模拟面试」，在对话中答题并查看反馈。学习复盘记录写入本地 SQLite。 |

## 启动方式

在项目根目录打开 PowerShell。首次在新环境使用时，按需用 Python 3.12 安装报告依赖。已具备依赖的环境直接启动。

```powershell
python -m pip install -r .\Python办公自动化\requirements.txt
.\统一助手\启动工作台.ps1
```

打开 [助手对话](http://127.0.0.1:8780/#chat)。可通过 `-Python` 指定解释器，或用 `-Port` 指定回环端口。

### 接通真实 MySQL

准备名为 `ai-mysql` 的 MySQL 8.4 容器，创建 `ai_office` 数据库，并通过本地方式配置容器的 `MYSQL_ROOT_PASSWORD`。该配置由 Docker 管理。使用已有环境时核对名称与库名即可。

```powershell
python -X utf8 -B .\Dify联调\research_bridge.py
```

此命令幂等导入项目自带的公开调研快照。独立图表页在数据库不可用时会标记并显示归档快照。对话中的 MySQL 查询及依赖它的报告需要真实数据库连接。详见[数据库联调说明](Dify联调/README.md)。

### Dify、CLI 和 MCP

- 发布包 `Dify工作流/` 提供商业数据分析、统一助手和知识库问答的草稿 DSL。导入自己的 Dify 实例后，按需绑定 Database 插件凭据、知识库和本地联调令牌。详见[工作流联调说明](Dify联调/README.md)和[统一入口说明](统一助手/README.md)。
- CLI 运行 `python -X utf8 -B .\统一助手\assistant.py '开始模拟面试'`。MCP 客户端通过 stdio 启动 `python -X utf8 -B .\统一助手\mcp_stdio.py`。

## 样例与验收

查看 [Word、Excel 和 PNG 样例](Python办公自动化/)、[Dify 成果](Dify联调/generated/)和[交付记录](PROGRESS.md)。发布包的 `演示成果/` 额外收录工作台截图和报告样例。示例图表与报告均注明数据口径或来源。
