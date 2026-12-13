# 本地竞品调研报告 API

HTTP 服务复用现有 Python 渲染器。接收调研正文、量化数据和绘图配置，返回 Excel、Word 与 PNG 的下载清单。每次成功提交都会生成一个独立任务，成果保存在本目录下的 `generated/<job_id>`。

## 启动和调用

使用已具备 `openpyxl`、`python-docx` 与 `Pillow` 的 Python。本项目现有 Codex Python 已验证可用，无需安装额外的 HTTP 框架。

```powershell
Set-Location -LiteralPath './Python办公自动化API'
$apiPython = (Get-Command python).Source
& $apiPython -B .\server.py
```

启动后在另一 PowerShell 窗口用 [示例请求.json](示例请求.json) 调用。示例数据来自已有机器人竞品报告。

```powershell
Set-Location -LiteralPath './Python办公自动化API'
$base = 'http://127.0.0.1:8765'
Invoke-RestMethod "$base/health"
$result = Invoke-RestMethod "$base/v1/reports" -Method Post -ContentType 'application/json; charset=utf-8' -InFile '.\示例请求.json'
$result.artifacts | Format-Table file_id, filename, size_bytes, download_path
```

生成结果已在 `generated\<job_id>`。如需模拟 Dify 下载，用基础地址拼接 `download_path` 发起 GET。退出服务可按 Ctrl+C。`--port 0` 可让系统分配端口，实际地址会输出到启动窗口。`--output-dir` 可指定另一输出目录。

## JSON 输入

POST 内容类型为 `application/json`，UTF-8 请求体最多 2 MiB。两种正文入口任选其一，均须附上 `metrics` 与 `charts`。

| 字段 | 格式与约束 |
| --- | --- |
| `report` | 对象，含 `title`、`as_of_date`（`YYYY-MM-DD`）、`summary`、`sources`（来源编号到 URL 的对象）和 `sections`（按 `number` 从 1 到 9）。每节的 `blocks` 支持 `{"type":"paragraph","text":"…"}`、`{"type":"bullet","text":"…"}` 和 `{"type":"table","headers":["…"],"rows":[["…"]]}`。正文引用格式为 `[来源名称][S01]`，对应 `sources.S01`。 |
| `report_markdown` | 原生成器可读的九节 Markdown 文本，含一级标题、编号二级标题、表格及文末 `[S01]: https://…` 来源定义。支持把已有报告全文放入该字段。 |
| `metrics` | 2–100 项。每项含 `id`、`company`、`name`、`period`、`unit`、`status`、`scope`、`source` 和 `value`。`source` 引用报告来源编号。`value` 为 JSON 数字，待验证时传 `null` 且 `status` 为 `待验证`。百分数如 `26.1` 搭配单位 `%`。 |
| `charts` | 1–8 张。每张含 `title`、`series`（2–8 个 `{"metric_id":"…","label":"…"}`），可选 `subtitle`、`note` 和 `missing_metric_ids`。同图数值须来自相同期间、单位、证据状态、统计口径与来源。缺失项通过 `missing_metric_ids` 指定，在 `note` 中说明为何未入图。 |

Excel 沿用原表型。第 1、4、5、6、7 节至少各有一张三列表，第 2 节至少有一张四列表。比较对象数量变化时，第 2 节的四列可写为「维度、对象、能力、条件与来源」，按对象分行。表头和单元格传文本，量化数据在 `metrics` 传数字。服务校验来源编号、URL 格式和图表口径，证据核查由上游调研节点负责。

## JSON 输出与下载

| 请求 | 成功结果 |
| --- | --- |
| `GET /health` | `200`，`{"status":"ok"}` |
| `POST /v1/reports` | `201`，`status` 为 `completed`，另有 `job_id` 和 `artifacts` 数组 |
| `GET /v1/reports/{job_id}/files/{file_id}` | `200`，以附件下载文件 |

`artifacts` 每项含 `file_id`、`kind`、`filename`、`media_type`、`size_bytes` 和相对 `download_path`。Excel 和 Word 的 ID 分别为 `excel`、`word`，图表从 `chart-01` 编号。一个 POST 对应一个新任务。客户端超时时，应先核实是否已生成结果再重试。生成成功后才可下载文件。

失败格式为 `{"error":{"code":"invalid_data","message":"具体原因"}}`。常用状态码为 `400`（JSON 或请求长度有误）、`401`（认证失败）、`404`（接口或文件不存在）、`413`（请求超限）、`415`（非 JSON）、`422`（数据未通过校验）、`503`（正在处理两个任务）。

## 与 Dify 对接

默认使用回环地址。已有自托管 Dify 且确需私网连接时，可用 `--host` 绑定明确的 RFC1918 IPv4，并在服务进程环境中配置 `REPORT_API_TOKEN`。配置令牌后，各接口均需 `Authorization: Bearer <token>`。在受控环境中使用本地 HTTP，并按需要管理成果保留周期。

详见 [Dify 接入说明](Dify接入说明.md)，其中给出了 HTTP 生成节点、响应解析和 GET 下载节点配置。

## 本地测试

```powershell
& $apiPython -B -m unittest -v test_service
```

测试使用临时输出路径和动态回环端口，退出时关闭服务。验收包含文件格式与内容、重复提交隔离、输入校验和原有文件哈希。
