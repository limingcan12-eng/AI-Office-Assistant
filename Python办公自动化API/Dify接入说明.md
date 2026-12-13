# Dify 工作流接入本地报告生成服务

工作流把已核实的竞品调研数据发送到本地 API。API 同步生成 Excel、Word 和配置中的 PNG 图表，并返回文件清单。使用自托管 Dify，在测试运行中即可验证接口，无需发布工作流。

## 1. 确认 Dify 能访问服务

先按 [API 启动说明](README.md) 运行服务。在 Windows 宿主机用 `GET http://127.0.0.1:8765/health` 检查服务，再从 Dify 的 HTTP 请求节点运行一次 `GET /health`，确认 Dify 的实际网络路径也能到达。两个测试需要分别通过。

| Dify 运行位置 | 基础地址 `report_base_url` |
| --- | --- |
| 与 Python 服务共用宿主机网络的自托管进程 | `http://127.0.0.1:8765`。如请求仍走代理，以代理实际能访问的地址为准。 |
| Docker 自托管 | 在获准的私网环境中，使用容器能访问的宿主机私网 IPv4 或对应内部域名。容器内的 `127.0.0.1` 指向容器自身。Docker Desktop 的 `host.docker.internal` 可用于定位宿主机，但仍需验证该地址能连到实际监听接口。 |
| Dify Cloud | HTTP 请求从 Dify 云端运行，无法直接通过本机 `127.0.0.1` 访问服务。当前本地方案使用自托管 Dify 验证后续接入。 |

默认服务只绑定回环地址。已有 Docker 自托管且获准使用私网时，将服务绑定到指定的 RFC1918 私网 IPv4，启动进程前设置 `REPORT_API_TOKEN`，并在 Dify 用 Secret 保存同一令牌。服务器端请求和下载节点均传入 `Authorization: Bearer <token>`。将端口访问限制在获准的 Dify 运行环境。Docker 自托管的 SSRF 代理若拦截私网，按当前版本文档精确允许目标 IP 或内部域名，如 `SSRF_PROXY_ALLOW_PRIVATE_IPS` 或 `SSRF_PROXY_ALLOW_PRIVATE_DOMAINS`。 [Dify Docker 连接说明](https://docs.dify.ai/en/self-host/deploy/troubleshooting/docker-issues#cannot-access-localhost-services) · [Dify SSRF 代理配置](https://docs.dify.ai/en/self-host/deploy/configuration/environments#ssrf-proxy) · [Docker 宿主机网络文档](https://docs.docker.com/desktop/features/networking/)

## 2. 配置第一个可测的工作流

1. 新建 **Workflow**。在 **开始／用户输入** 节点加入必填的段落文本变量 `payload_json`，测试时完整粘贴 [示例请求.json](示例请求.json) 的内容。若当前版本提供字符上限设置，确保它能容纳完整示例。将 `report_base_url` 固定为已通过健康检查的地址，可放入工作流的字符串环境变量。 [Dify 用户输入节点](https://docs.dify.ai/en/self-host/use-dify/nodes/user-input)
2. 添加 **HTTP 请求** 节点“生成报告”，配置方法 `POST` 和 URL `<report_base_url>/v1/reports`。在变量选择器插入真实变量。设置请求头 `Content-Type: application/json`，Body 选 **Raw Text**，内容仅插入 `payload_json` 字符串变量。它本身已经是完整 JSON，直接传递可保留 Markdown 换行、嵌套数组和 `null`。启用令牌时，通过变量选择器插入环境中的 Secret。 [Dify HTTP 请求节点](https://docs.dify.ai/en/self-host/use-dify/nodes/http-request#configuration)
3. 关闭生成请求的失败自动重试。每次成功提交会生成一个新的 `job_id`。首次可将读取超时设为 60 秒，再根据测试运行调整。成功时检查 `status_code` 为 `201`，`body` 中的 `status` 为 `completed`。在节点的错误处理设置中选 **失败分支（Fail Branch）** 并接到 **输出**。收到 API 响应时保留状态码和 `body`，其中包括 `error.code` 和 `error.message`。网络失败时输出节点错误。 [Dify 超时及重试说明](https://docs.dify.ai/en/self-host/use-dify/nodes/http-request#error-handling-and-retries) · [Dify 输出节点](https://docs.dify.ai/en/self-host/use-dify/nodes/output)

后续接上竞品调研节点时，将它产出的结构化对象按 API 合同组装。请求顶层提交 `report` 或 `report_markdown`，另带 `metrics` 和 `charts` 数组。用代码节点的 `json.dumps(payload, ensure_ascii=False)` 将完整对象转成一个字符串，再传给同一个 HTTP 请求节点。指标须保留原始来源编号、统计期间、单位和口径，待验证数值传 `null`，图表通过 `metric_id` 引用已核实指标。 [Dify 代码节点](https://docs.dify.ai/en/self-host/use-dify/nodes/code)

## 3. 返回文件或文件清单

最简单的输出是把“生成报告”的 `body` 对应为输出节点的字符串 `report_manifest`。调用方用基础地址拼接每项 `download_path` 下载文件。需要由 Dify 返回可下载的文件变量时，可在成功分支添加 Python **代码**节点，将输入 `body` 绑定到“生成报告”的 `body`，并将以下四个输出变量都声明为 String。

```python
import json


def main(body: str) -> dict:
    manifest = json.loads(body) if isinstance(body, str) else body
    if manifest.get("status") != "completed":
        raise ValueError("报告尚未生成完成")
    files = {item["file_id"]: item for item in manifest["artifacts"]}
    return {
        "job_id": manifest["job_id"],
        "excel_path": files["excel"]["download_path"],
        "word_path": files["word"]["download_path"],
        "files_json": json.dumps(manifest["artifacts"], ensure_ascii=False),
    }
```

分别添加 **HTTP 请求 GET** 节点，将相同基础地址与代码节点产出的 `excel_path`、`word_path` 拼接。图表也从文件清单读取 `download_path`，示例中 ID 从 `chart-01` 开始。若启用了令牌，每个 GET 使用相同认证。将 GET 节点的 `files` 绑定到 **输出**，同时输出 `job_id` 或 `files_json` 便于后续定位。 [Dify HTTP 文件下载及响应变量](https://docs.dify.ai/en/self-host/use-dify/nodes/http-request#file-operations) · [Dify 输出节点](https://docs.dify.ai/en/self-host/use-dify/nodes/output)

## 验收

- 正常输入能返回 `201`、任务 ID 和各文件的 `download_path`，并可以下载、打开文件。
- 填入非法 JSON 或缺少必填字段会进入错误分支。核对异常响应中的结构化错误信息。
- 若本机健康检查通过、Dify 节点仍无法访问，先从运行 Dify 的环境核对宿主机地址、服务绑定、令牌与代理规则，再测试生成。
