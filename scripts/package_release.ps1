$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$DistDir = Join-Path $Root "dist\NovelAssetGenerator"
$ReleaseDir = Join-Path $Root "release"
$ZipPath = Join-Path $ReleaseDir "NovelAssetGenerator.zip"

if (!(Test-Path (Join-Path $DistDir "NovelAssetGenerator.exe"))) {
    powershell -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "build_exe.ps1")
}

New-Item -ItemType Directory -Force -Path $ReleaseDir | Out-Null

$Readme = Join-Path $DistDir "README.txt"
@(
    "小说资产生成器 第二版开发版",
    "",
    "打开方式：",
    "双击 NovelAssetGenerator.exe",
    "",
    "首次使用：",
    "1. 在 API 设置页面填写 geeknow.top API Key。",
    "2. 粘贴小说正文，或导入 TXT / DOCX 文件。",
    "3. 点击提取资产。",
    "4. 检查并编辑人物、场景、道具。",
    "5. 设置全局风格和图片比例。",
    "6. 可以生成当前资产，也可以生成全部资产。",
    "7. 软件启动后会自动显示测试文件夹里的所有项目。",
    "8. 每个项目默认保存在测试文件夹下的独立项目目录里。",
    "9. 生成图片默认保存在当前项目的 pdownload 文件夹里。",
    "10. 第二版支持项目重命名、删除、资产搜索、失败重试、停止队列、图片库和日志导出。",
    "11. 第二版支持 API 连接测试、项目统计、资产统计、提示词字数和资产清单 CSV 导出。",
    "12. 第二版支持项目备份；删除项目会移入 project_recycle_bin，不再直接删除。",
    "",
    "说明：",
    "API Key 只保存在当前电脑的本地配置中，不会写入项目文件。"
) | Set-Content -Path $Readme -Encoding UTF8

if (Test-Path $ZipPath) {
    Remove-Item $ZipPath -Force
}
Compress-Archive -Path (Join-Path $DistDir "*") -DestinationPath $ZipPath -Force

Write-Host "Release package:"
Write-Host $ZipPath
