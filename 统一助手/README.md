# AI综合自动化办公助手统一入口

## 本地运行

在项目根目录用已有 Python 调用 “python -X utf8 -B .\统一助手\assistant.py ‘模拟面试’”，也可在一个请求里要求“查询 MySQL 当前批次，分析份额并生成图表，最后生成报告”。参数较多时传入 “--params 文件.json”。可使用 “--tool research|office|knowledge|social|database|learning” 明确运行一个工具。

自动调度按内置业务词和任务分隔语识别可执行步骤。当请求同时包含批次查询与报告生成时，先从 MySQL 获取统计和报告所需的批次数据，再把同一份数据交给已有 Python 报告服务。网页同时展示该批次图表。复合结果通过 `steps` 返回，各步独立记录状态。依赖的数据缺失时跳过报告，独立步骤仍可完成。单工具调用继续返回原有 `tool` 和 `result` 结构。目标缺失时追问，明确超出支持范围时返回具体说明。

| 工具 | 参数与执行边界 |
| --- | --- |
| research | 传入 dataset=humanoid_snapshot，返回既有来源和日期。新增研究依据竞品 Skill，由具备联网权限的调研工作流采集。 |
| office | 接收原报告 API 的 payload 或数据库 batch_id。服务地址和令牌由本机进程环境配置。 |
| knowledge | 默认检索项目文档，可显式提供 question。本地返回证据行号。Dify 端的知识库问答有原生检索、证据引用和无证据兜底。 |
| social | 可传 platform 或 metric。Bluesky 使用真实快照，国内平台按授权数据说明导入后从固定目录读取。 |
| database | 接收 batch_id，只运行已有数据库查询；原 Dify 工作流负责 ECharts 和附件。 |
| learning | mode 为 interview 时，输入 topic、可选 answer。mode 为 review 时，输入 topic、learned、gap、action，记录写入 SQLite。 |

## Dify 与 Agent 工具

已在 [Dify 统一入口](http://localhost/apps) 验证自然语言请求分别进入面试、自媒体和项目知识检索工具。使用 PowerShell 的 Read-Host 为 OFFICE_ASSISTANT_TOKEN 设置本地令牌，启动 “python -X utf8 -B .\统一助手\dify_session.py”，然后在 Dify 草稿的环境变量 OFFICE_ASSISTANT_TOKEN 填同一个值。需要运行办公报告时，同时按原报告联调说明启动服务，并把 OFFICE_REPORT_URL 和适用的 REPORT_API_TOKEN 设置到统一助手进程环境中。

独立回环 API 使用 “python -X utf8 -B .\统一助手\assistant.py --serve”，接口为 POST /run，工具契约在 GET /openapi.json。Dify Agent 用此契约注册 API 时可采用[系统提示词](系统提示词.md)。Dify 原生检索问答和商业报告可分别调用已有工作流。当前统一 Workflow 的知识工具使用本地文档基线。网页 `POST /api/chat` 通过 `Accept: application/x-ndjson` 获取阶段、已完成子任务和最终结果。普通 JSON 客户端一次获取完整结果。

Agent 应通过工具登记的契约调用服务，不拼接任意数据库语句，不提交自由指定的本机路径。已注册的竞品 Skill 提供研究规则，现有 Playwright MCP 可用于获准的联网采集。本地 MCP 客户端可用 “python -X utf8 -B .\统一助手\mcp_stdio.py” 按 stdio 启动同一工具。Dify Agent Backend 已运行，Local Sandbox 已达到 healthy。现有 [Agents 工作区](http://localhost/agents) 暂无原生 Agent 草稿，业务工具注册与 MCP 联合调度待验收。 [MCP 标准传输](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)
