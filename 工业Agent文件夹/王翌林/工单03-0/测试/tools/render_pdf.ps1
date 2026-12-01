# 用 Edge 无头模式把 HTML 报告打印为 PDF，并截取看板/工作台截图
$ErrorActionPreference = "Stop"
$Edge = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
$Root = "\\wsl.localhost\Ubuntu-22.04\home\dabaie\code\实训二\工单03-0"
$Tmp = Join-Path $env:LOCALAPPDATA "Temp\wo03-render"
New-Item -ItemType Directory -Force -Path $Tmp | Out-Null
$Profile = Join-Path $Tmp "edge-profile"

function Render-Pdf([string]$HtmlName, [string]$PdfName) {
    $src = Join-Path $Root "docs\$HtmlName"
    $dst = Join-Path $Tmp $PdfName.Replace(".pdf", ".html")
    Copy-Item $src $dst -Force
    $fileUrl = "file:///" + ($dst -replace "\\", "/")
    $pdf = Join-Path $Tmp $PdfName
    Start-Process -FilePath $Edge -Wait -ArgumentList @(
        "--headless=new", "--disable-gpu", "--no-sandbox", "--disable-extensions",
        "--user-data-dir=$Profile", "--no-pdf-header-footer",
        "--print-to-pdf=$pdf", $fileUrl
    )
    Copy-Item $pdf (Join-Path $Root "docs\$PdfName") -Force
    Write-Host "PDF -> docs\$PdfName"
}

function Capture-Png([string]$HtmlName, [string]$PngName, [int]$Width = 1680, [int]$Height = 1500) {
    $src = Join-Path $Root "docs\$HtmlName"
    $dst = Join-Path $Tmp $PngName.Replace(".png", ".html")
    Copy-Item $src $dst -Force
    $fileUrl = "file:///" + ($dst -replace "\\", "/")
    $png = Join-Path $Tmp $PngName
    Start-Process -FilePath $Edge -Wait -ArgumentList @(
        "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
        "--user-data-dir=$Profile", "--window-size=$Width,$Height",
        "--screenshot=$png", $fileUrl
    )
    Copy-Item $png (Join-Path $Root "docs\images\$PngName") -Force
    Write-Host "PNG -> docs\images\$PngName"
}

Render-Pdf "WO-003-0-REPORT.html" "WO-003-0-REPORT.pdf"
Capture-Png "验收看板.html" "acceptance_dashboard.png"
