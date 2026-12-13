param(
    [string]$Python = $env:OFFICE_PYTHON,
    [int]$Port = 8780
)
$ErrorActionPreference = 'Stop'

if (-not $Python) {
    $projectPython = Get-Command python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($projectPython) { $Python = $projectPython.Source }
    if ($Python) {
        & $Python -B -c 'import docx, openpyxl, PIL' 2>$null
        if ($LASTEXITCODE -ne 0) { $Python = $null }
    }
}
if (-not $Python) {
    throw '请用 -Python 指定已安装报告依赖的 Python 解释器。'
}
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw '请用 -Python 指定已有 docx、openpyxl 和 Pillow 的 Python 解释器。'
}

& $Python -X utf8 -B (Join-Path $PSScriptRoot 'workspace.py') --port $Port
exit $LASTEXITCODE
