# 热点雷达 NewsRadar - Windows 分发版构建脚本
# 用法（项目根目录）：
#   powershell -ExecutionPolicy Bypass -File tools\build_windows.ps1
#   powershell -ExecutionPolicy Bypass -File tools\build_windows.ps1 -FfmpegPath D:\ffmpeg.exe -IsccPath "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
# 产物：dist\NewsRadar\（目录版）、dist\release\NewsRadar-Setup-<版本>-win64.exe、dist\release\NewsRadar-<版本>-win64-portable.zip、SHA256SUMS.txt

[CmdletBinding()]
param(
    [string]$Version = "",
    [string]$Python = "",
    [string]$FfmpegPath = "",
    [string]$IsccPath = "",
    [switch]$SkipTests,
    [switch]$SkipPyInstaller,
    [switch]$SkipInstaller,
    [switch]$SkipGuiSmoke
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root

function Restore-EnvVar([string]$Name, $OldValue) {
    if ($null -eq $OldValue) {
        Remove-Item "Env:$Name" -ErrorAction SilentlyContinue
    } else {
        Set-Item "Env:$Name" $OldValue
    }
}

# ---------- 版本 ----------
$initPath = Join-Path $Root "news_radar\__init__.py"
$initText = Get-Content -LiteralPath $initPath -Raw -Encoding UTF8
if ($initText -notmatch '__version__\s*=\s*["'']([^"'']+)["'']') {
    throw "无法从 news_radar\__init__.py 读取版本号"
}
$ActualVersion = $Matches[1]
if ($Version -and $Version -ne $ActualVersion) {
    throw "传入版本 $Version 与代码版本 $ActualVersion 不一致，请同步修改 news_radar\__init__.py 与 packaging\version_info.txt"
}
$Version = $ActualVersion
$viText = Get-Content -LiteralPath (Join-Path $Root "packaging\version_info.txt") -Raw -Encoding UTF8
$verParts = @($Version.Split('.')) + @('0', '0')
$expectedFileVers = "filevers=($($verParts[0]), $($verParts[1]), $($verParts[2]), 0)"
if ($viText -notmatch [regex]::Escape($expectedFileVers) -or $viText -notmatch [regex]::Escape("`"ProductVersion`", `"$Version`"")) {
    throw "packaging\version_info.txt 的版本与 news_radar\__init__.py ($Version) 不一致，请先同步"
}
Write-Host "== 构建 热点雷达 NewsRadar v$Version =="

# ---------- Python ----------
if (-not $Python) {
    $localPy = "C:\Users\bingji\AppData\Local\Programs\Python\Python313\python.exe"
    if (Test-Path -LiteralPath $localPy) {
        $Python = $localPy
    } else {
        $pyCmd = Get-Command python -ErrorAction SilentlyContinue
        if ($pyCmd) { $Python = $pyCmd.Source }
    }
}
if (-not $Python -or -not (Test-Path -LiteralPath $Python)) {
    throw "未找到 Python，请通过 -Python 指定 python.exe 路径"
}
Write-Host "Python: $Python"

# ---------- FFmpeg ----------
$ffCandidates = @()
if ($FfmpegPath) { $ffCandidates += $FfmpegPath }
if ($env:NEWS_RADAR_BUILD_FFMPEG) { $ffCandidates += $env:NEWS_RADAR_BUILD_FFMPEG }
if ($env:FFMPEG_PATH) { $ffCandidates += $env:FFMPEG_PATH }
$ffCandidates += @(
    (Join-Path $Root "third_party\ffmpeg.exe"),
    "C:\Users\bingji\.local\bin\ffmpeg.exe"
)
$ffCmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
if ($ffCmd) { $ffCandidates += $ffCmd.Source }
$FfmpegPath = ""
foreach ($c in $ffCandidates) {
    if ($c -and (Test-Path -LiteralPath $c -PathType Leaf)) {
        $FfmpegPath = (Resolve-Path -LiteralPath $c).Path
        break
    }
}
if (-not $FfmpegPath) {
    throw "未找到 ffmpeg.exe。请用 -FfmpegPath 指定，或放到 third_party\ffmpeg.exe，或设置环境变量 NEWS_RADAR_BUILD_FFMPEG。"
}
Write-Host "FFmpeg: $FfmpegPath"

# ---------- 1. 单元测试 ----------
if (-not $SkipTests) {
    Write-Host "==> [1/5] 运行单元测试"
    $oldIo = $env:PYTHONIOENCODING
    $oldQt = $env:QT_QPA_PLATFORM
    $env:PYTHONIOENCODING = "utf-8"
    $env:QT_QPA_PLATFORM = "offscreen"
    try {
        & $Python -m unittest discover -s tests
        if ($LASTEXITCODE -ne 0) { throw "单元测试失败" }
    } finally {
        Restore-EnvVar "PYTHONIOENCODING" $oldIo
        Restore-EnvVar "QT_QPA_PLATFORM" $oldQt
    }
} else {
    Write-Host "==> [1/5] 跳过单元测试（-SkipTests）"
}

# ---------- 2. PyInstaller ----------
$distDir = Join-Path $Root "dist"
$appDir = Join-Path $distDir "NewsRadar"
$exePath = Join-Path $appDir "NewsRadar.exe"
if (-not $SkipPyInstaller) {
    Write-Host "==> [2/5] PyInstaller 构建目录版"
    if (Test-Path -LiteralPath $appDir) { Remove-Item -LiteralPath $appDir -Recurse -Force }
    $oldBuildFfmpeg = $env:NEWS_RADAR_BUILD_FFMPEG
    $env:NEWS_RADAR_BUILD_FFMPEG = $FfmpegPath
    try {
        & $Python -m PyInstaller --noconfirm --clean `
            --distpath $distDir `
            --workpath (Join-Path $Root "build\pyinstaller") `
            (Join-Path $Root "packaging\NewsRadar.spec")
        if ($LASTEXITCODE -ne 0) { throw "PyInstaller 构建失败" }
    } finally {
        Restore-EnvVar "NEWS_RADAR_BUILD_FFMPEG" $oldBuildFfmpeg
    }
} else {
    Write-Host "==> [2/5] 跳过 PyInstaller（-SkipPyInstaller）"
}
if (-not (Test-Path -LiteralPath $exePath)) { throw "未找到打包结果: $exePath" }

# ---------- 3. 打包后自检 ----------
Write-Host "==> [3/5] 打包产物自检"
$smokeRoot = Join-Path $Root "build\smoke\selftest"
if (Test-Path -LiteralPath $smokeRoot) { Remove-Item -LiteralPath $smokeRoot -Recurse -Force }
New-Item -ItemType Directory -Force -Path $smokeRoot | Out-Null
$oldHome = $env:NEWS_RADAR_HOME
$oldPortable = $env:NEWS_RADAR_PORTABLE
$oldQt = $env:QT_QPA_PLATFORM
$env:NEWS_RADAR_HOME = $smokeRoot
Remove-Item Env:NEWS_RADAR_PORTABLE -ErrorAction SilentlyContinue
Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue
try {
    $selfJson = Join-Path $smokeRoot "selftest.json"
    $proc = Start-Process -FilePath $exePath -ArgumentList "--self-test", "`"$selfJson`"" -PassThru
    if (-not $proc.WaitForExit(120000)) {
        try { $proc.Kill() } catch { }
        throw "打包自检超时（120 秒）"
    }
    if ($proc.ExitCode -ne 0) {
        if (Test-Path -LiteralPath $selfJson) { Get-Content -LiteralPath $selfJson -Raw -Encoding UTF8 | Write-Host }
        throw "打包自检失败（退出码 $($proc.ExitCode)）"
    }
    $selfData = Get-Content -LiteralPath $selfJson -Raw -Encoding UTF8 | ConvertFrom-Json
    if (-not $selfData.ok) {
        Get-Content -LiteralPath $selfJson -Raw -Encoding UTF8 | Write-Host
        throw "打包自检未通过"
    }
    Write-Host ("  自检通过：v{0}，{1} 个新闻源 / {2} 个板块，内置 FFmpeg {3}" -f $selfData.version, $selfData.checks.config.detail.sources, $selfData.checks.config.detail.categories, $selfData.checks.ffmpeg.detail.version)

    if (-not $SkipGuiSmoke) {
        $guiRoot = Join-Path $Root "build\smoke\gui"
        if (Test-Path -LiteralPath $guiRoot) { Remove-Item -LiteralPath $guiRoot -Recurse -Force }
        New-Item -ItemType Directory -Force -Path $guiRoot | Out-Null
        $env:NEWS_RADAR_HOME = $guiRoot
        $shot = Join-Path $guiRoot "smoke_front.png"
        $proc2 = Start-Process -FilePath $exePath -ArgumentList "--no-fetch", "--page", "front", "--screenshot", "`"$shot`"" -PassThru
        if (-not $proc2.WaitForExit(120000)) {
            try { $proc2.Kill() } catch { }
            throw "GUI 冒烟测试超时（120 秒）"
        }
        if ($proc2.ExitCode -ne 0) { throw "GUI 冒烟测试失败（退出码 $($proc2.ExitCode)）" }
        if (-not (Test-Path -LiteralPath $shot) -or (Get-Item -LiteralPath $shot).Length -lt 10000) {
            throw "GUI 冒烟测试未生成有效截图: $shot"
        }
        Write-Host "  GUI 冒烟测试通过：$shot"
    }
} finally {
    Restore-EnvVar "NEWS_RADAR_HOME" $oldHome
    Restore-EnvVar "NEWS_RADAR_PORTABLE" $oldPortable
    Restore-EnvVar "QT_QPA_PLATFORM" $oldQt
}

# ---------- 4. 便携版 ----------
Write-Host "==> [4/5] 生成便携版 zip"
$releaseDir = Join-Path $distDir "release"
New-Item -ItemType Directory -Force -Path $releaseDir | Out-Null
$portableParent = Join-Path $Root "build\portable"
if (Test-Path -LiteralPath $portableParent) { Remove-Item -LiteralPath $portableParent -Recurse -Force }
$stageName = "NewsRadar-$Version-portable"
$stageDir = Join-Path $portableParent $stageName
New-Item -ItemType Directory -Force -Path $stageDir | Out-Null
Copy-Item -Path (Join-Path $appDir "*") -Destination $stageDir -Recurse -Force
Set-Content -LiteralPath (Join-Path $stageDir "portable.flag") -Value "portable mode: config, data and reports stay next to NewsRadar.exe" -Encoding UTF8
Copy-Item -LiteralPath (Join-Path $Root "packaging\windows\使用说明.txt") -Destination (Join-Path $stageDir "使用说明.txt") -Force
$stageDocs = Join-Path $stageDir "docs"
New-Item -ItemType Directory -Force -Path $stageDocs | Out-Null
Copy-Item -LiteralPath (Join-Path $Root "LICENSE") -Destination $stageDocs -Force
Copy-Item -LiteralPath (Join-Path $Root "THIRD_PARTY_NOTICES.md") -Destination $stageDocs -Force
if (Test-Path -LiteralPath (Join-Path $Root "licenses")) {
    Copy-Item -LiteralPath (Join-Path $Root "licenses") -Destination $stageDocs -Recurse -Force
}
$zipPath = Join-Path $releaseDir "NewsRadar-$Version-win64-portable.zip"
if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
& $Python (Join-Path $Root "tools\make_zip.py") $portableParent $stageName $zipPath
if ($LASTEXITCODE -ne 0) { throw "便携版 zip 生成失败" }

# ---------- 5. 安装包 ----------
if ($SkipInstaller) {
    Write-Host "==> [5/5] 跳过 Inno Setup 安装包（-SkipInstaller）"
} else {
    Write-Host "==> [5/5] 生成 Inno Setup 安装包"
    if (-not $IsccPath) {
        $isccCandidates = @()
        if ($env:ISCC_PATH) { $isccCandidates += $env:ISCC_PATH }
        $isccCmd = Get-Command iscc -ErrorAction SilentlyContinue
        if ($isccCmd) { $isccCandidates += $isccCmd.Source }
        $isccCandidates += @(
            "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
            "C:\Program Files\Inno Setup 6\ISCC.exe",
            (Join-Path $Root "build\tools\InnoSetup6\ISCC.exe")
        )
        foreach ($c in $isccCandidates) {
            if ($c -and (Test-Path -LiteralPath $c -PathType Leaf)) {
                $IsccPath = (Resolve-Path -LiteralPath $c).Path
                break
            }
        }
    }
    if (-not $IsccPath -or -not (Test-Path -LiteralPath $IsccPath -PathType Leaf)) {
        throw "未找到 ISCC.exe（Inno Setup 6）。请安装 Inno Setup，或用 -IsccPath 指定，或加 -SkipInstaller 只生成便携版。"
    }
    & $IsccPath "/DAppVersion=$Version" (Join-Path $Root "packaging\windows\NewsRadar.iss")
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup 编译失败" }
    $setupPath = Join-Path $releaseDir "NewsRadar-Setup-$Version-win64.exe"
    if (-not (Test-Path -LiteralPath $setupPath)) { throw "未找到安装包输出: $setupPath" }
}

# ---------- 校验和 ----------
$artifacts = Get-ChildItem -LiteralPath $releaseDir -File | Where-Object { $_.Extension -in ".exe", ".zip" } | Sort-Object Name
$sumLines = foreach ($f in $artifacts) {
    $h = (Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash.ToLower()
    "$h  $($f.Name)"
}
[IO.File]::WriteAllLines((Join-Path $releaseDir "SHA256SUMS.txt"), [string[]]$sumLines, [Text.UTF8Encoding]::new($false))

Write-Host ""
Write-Host "== 构建完成 =="
Get-ChildItem -LiteralPath $releaseDir -File | Sort-Object Name | ForEach-Object {
    Write-Host ("  {0,-46} {1,8:N1} MB" -f $_.Name, ($_.Length / 1MB))
}
Write-Host "输出目录: $releaseDir"