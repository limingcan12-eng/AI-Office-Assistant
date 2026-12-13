# 竞品报告 · 数据库与 Dify 联调

## 已联调的工作流

在现有「AI商业数据分析工作流」草稿中，SQL 按报告批次取数。Python 从报告图表配置读取指标，保留原 `chart_labels`、`chart_data` 输出，并用 `result` 输出完整 JSON。HTTP 节点「生成并下载报告」接收 `result`，以 `Accept: application/zip` 请求现有 API。结果同时显示柱状图并通过 `report_files` 提供 ZIP，含 Excel、Word 和两张 PNG。

本轮使用临时令牌验收，结束后已移除。再次运行时，先按下面的命令启动联调会话，再在同一草稿的「生成并下载报告」节点选择「鉴权 → API-Key → Bearer」，填入刚为会话设置的同一令牌。点击「测试运行」，在结果附件上点击「下载」。如需继续使用原清单接口，省略 `Accept: application/zip`。

使用原 [竞品调研请求](../Python办公自动化API/示例请求.json)，保留原报告、来源编号、量化指标及口径。`null` 表示缺失，零值保留。样例是已有调研的历史快照。

## 本地回测

在项目根目录运行 `python -X utf8 -B .\Dify联调\research_bridge.py`。脚本通过 Docker 调用 `ai-mysql` 容器内的 MySQL 客户端，使用容器既有维护凭据。只在 `ai_office` 下管理 `ao_research_batches` 和 `ao_research_metrics`，按请求内容 SHA-256 幂等导入；不需要额外 Python 包。可传 `--batch-id` 仅回读，或在原报告 API 已启动时传 `--report-api http://127.0.0.1:8765`，把数据库回读结果提交到该 API。原 API 启动方式见 [README](../Python办公自动化API/README.md)。

预期回读 13 条指标，11 条已知，2 条待验证。两个已披露的同口径季度份额合计 45.9%，相差 6.3 个百分点，范围限于这两个对象。报告接口预期返回 Excel、Word 和 2 张 PNG。

## Dify 界面验收

当前本机版本为 Dify 1.20.0、`hjlarry/database` 0.0.6 和 `langgenius/echarts` 0.0.9。打开 [本地 Dify 工作室](http://localhost/apps)，登录后新建一个 Workflow 作为联调草稿。

运行 [report_session.py](report_session.py) 可启用本地报告联调会话。使用 [原 API 启动说明](../Python办公自动化API/README.md) 中已有的 Python 解释器，从项目根目录执行以下命令。输入一个仅本次联调用的令牌，并在 Dify HTTP 节点使用同一个 Secret。

```powershell
$env:REPORT_API_TOKEN = Read-Host '输入本次联调令牌' -MaskInput
& $apiPython -X utf8 -B .\Dify联调\report_session.py
Remove-Item Env:REPORT_API_TOKEN
```

该会话运行回环报告服务，并临时允许 Dify 经既有代理访问 `host.docker.internal:8765` 的报告路径。正常停止时恢复原代理配置。若会话被强制终止，重启现有 `docker-ssrf_proxy-1` 容器即可从原配置重新生成运行文件。已有验证中，代理默认拒绝该请求，临时规则下健康检查和报告生成、下载成功，其他路径仍返回 403。

1. **Database → 执行 SQL（`sql_execute`）**。选已有授权，格式选 `JSON`，查询粘贴 [workflow_query.sql](workflow_query.sql)。单节点运行后应返回一行，列名为 `payload_json`。若授权连接有误，在插件授权配置中使用网络内的 `ai-mysql:3306/ai_office` 和获准账号。实际工作流使用仅能读取两个 `ao_research_*` 表的账号。数据库密码通过 Dify 的授权表单提供。
2. **代码节点**。输入 `database_json` 绑定 Database 节点的 `json`，代码粘贴 [workflow_code.py](workflow_code.py)。将 `payload_json`、`chart_title`、`chart_axis`、`chart_data` 四个输出声明为 String。节点应输出 `26.1;19.8`，未知的 Optimus 份额仍在报告数据中保留 `null`，不会进入柱状图。
3. **ECharts → 柱状图**。把标题、`x_axis`、`data` 分别绑定上一步的 `chart_title`、`chart_axis`、`chart_data`。测试并检查两条柱及单位。插件 0.0.9 的原始图表结果通过 `text` 提供。
4. **HTTP 请求 → 报告 API**。先对 `http://host.docker.internal:8765/health` 试跑。健康检查和报告节点都加 `Authorization: Bearer <联调Secret>`。报告节点使用 `POST http://host.docker.internal:8765/v1/reports`、`Content-Type: application/json`，Body 选 Raw Text，只插入代码节点的 `payload_json` 变量。预期 HTTP 201 和 4 项 `artifacts`，随后按 `download_path` 验证文件下载。
5. **结束节点**。接收 HTTP 状态和文件清单，以及 ECharts 文本输出。先在草稿内完成验证，记录成功或出错节点。

本轮联调使用固定批次 SQL。后续接入新调研数据时，再把数据入库和经校验的批次选择纳入工作流。
