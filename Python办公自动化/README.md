# 人形机器人竞品调研自动化

一次运行生成 Excel 竞品对比、Word 调研报告和两张 PNG。输入为项目上一级目录中现有的九节 Markdown 报告。脚本读取原文和来源链接，从匹配到的原文提取数值。运行无需联网或启动 Office。

## 重新生成

在 PowerShell 进入交付目录，使用当前已具备依赖的 Codex Python 运行。首次生成可省略 `--overwrite`。当前目录已有成果，加此参数可重新生成同名文件。请先关闭打开的成果文件。

```powershell
Set-Location -LiteralPath './Python办公自动化'
$reportPython = (Get-Command python).Source
& $reportPython -B .\generate_report.py --overwrite
```

本次生成使用了 Codex 已有的 Python、openpyxl 3.1.5、python-docx 1.2.0 和 Pillow 13.0.0。若 Codex 更新导致路径变化，或需要脱离 Codex 运行，可在 D 盘建立专用环境。

```powershell
# 仅在选用的 Python 缺少依赖时执行
Set-Location -LiteralPath './Python办公自动化'
& (Get-Command python).Source -m venv .venv
& '.\.venv\Scripts\python.exe' -m pip install --no-cache-dir -r .\requirements.txt
& '.\.venv\Scripts\python.exe' -B .\generate_report.py --overwrite
```

## 用其他报告重跑

```powershell
& $reportPython -B .\generate_report.py --source './新版竞品报告.md' --config '.\指标配置.json' --output-dir '.\新版输出'
```

- 输入沿用现有报告的九节编号、对比表列数和 Markdown 引用式链接。更换研究对象、期间或数据表述时，同步修改配置中的指标名、来源编号、统计期间、口径和匹配表达式。输入 `--help` 可查看参数。
- 指标匹配必须在配置的章节和来源对应行中唯一找到数值。来源编号无效、匹配缺失或重复会在写入结果前报错。待验证值在 Excel 的数值列留空，并在证据状态列标明原因。
- 两张图分别使用 Counterpoint 的同季度全球出货份额估算、宇树招股书的同年度出货量和销量。图表检查来源、期间、单位、证据状态和统计范围是否一致。Optimus 的对应份额缺口保留在图注中。更换图表时同步更新标题、图注及 `series`，每项连接到一个指标 ID。
- 图表默认使用本机已装中文字体。另需指定字体时传入 `--font`，给出中文 TTF、TTC 或 OTF 文件。
