# 热点雷达 NewsRadar - 一键推送 GitHub 并触发自动 Release
# 前置条件：
#   1) 已在 GitHub 新建空仓库（不要勾选 README / .gitignore / License）；
#   2) 已在本机完成 GitHub 登录授权（Git Credential Manager、SSH key 或 PAT）；
#   3) 本地仓库已有 main 分支与 v0.5.1 标签（本工作区已准备好）。
# 用法：
#   powershell -ExecutionPolicy Bypass -File tools\publish_github.ps1 -RepoUrl https://github.com/<用户名>/<仓库名>.git

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$RepoUrl,
    [string]$Branch = "main"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root

# 查找 git：环境变量 GIT_EXE → PATH → 本工作区便携版 MinGit
$gitExe = ""
$candidates = @()
if ($env:GIT_EXE) { $candidates += $env:GIT_EXE }
$gitCmd = Get-Command git -ErrorAction SilentlyContinue
if ($gitCmd) { $candidates += $gitCmd.Source }
$candidates += @((Join-Path $Root "build\tools\MinGit\cmd\git.exe"))
foreach ($c in $candidates) {
    if ($c -and (Test-Path -LiteralPath $c -PathType Leaf)) { $gitExe = $c; break }
}
if (-not $gitExe) {
    throw "未找到 git。请安装 Git for Windows 或 GitHub Desktop，或设置环境变量 GIT_EXE 指向 git.exe。"
}
Write-Host "使用 Git: $gitExe"

if (-not (Test-Path -LiteralPath (Join-Path $Root ".git"))) {
    throw "当前目录不是 Git 仓库，请先在项目根目录执行 git init -b main 并提交。"
}

$normalized = $RepoUrl.Trim()
if ($normalized -notmatch '^(https://github\.com/|git@github\.com:)') {
    throw "RepoUrl 应形如 https://github.com/<用户名>/<仓库名>.git 或 git@github.com:<用户名>/<仓库名>.git"
}

$existing = & $gitExe remote get-url origin 2>$null
if ($LASTEXITCODE -eq 0 -and $existing) {
    $old = $existing.Trim()
    $same = $old -eq $normalized -or $old.TrimEnd("/") -eq $normalized.TrimEnd("/").TrimEnd(".git")
    if (-not $same) {
        throw "origin 已指向 $old，与传入的 $normalized 不同。如确认要更换：& '$gitExe' remote set-url origin $normalized"
    }
    Write-Host "origin 已存在: $old"
} else {
    & $gitExe remote add origin $normalized
    if ($LASTEXITCODE -ne 0) { throw "添加 origin 失败" }
    Write-Host "已添加 origin: $normalized"
}

Write-Host "==> 推送分支 $Branch"
& $gitExe push -u origin $Branch
if ($LASTEXITCODE -ne 0) {
    throw "推送 $Branch 失败：请检查仓库地址、网络与 GitHub 登录授权（PAT / GCM / SSH key）。"
}

$tags = @(& $gitExe tag --list "v*")
if ($tags.Count -eq 0) {
    Write-Host "未找到 v* 标签，跳过标签推送（可稍后执行 git tag v0.5.1 && git push origin v0.5.1）"
} else {
    foreach ($tag in $tags) {
        Write-Host "==> 推送标签 $tag（将触发 GitHub Actions 构建并创建 Release）"
        & $gitExe push origin $tag
        if ($LASTEXITCODE -ne 0) { throw "推送标签 $tag 失败" }
    }
}

Write-Host ""
Write-Host "源码与标签已推送。请打开仓库的 Actions 页面查看 Build Windows Release 进度；"
Write-Host "构建成功后，Releases 页面会自动出现安装包与便携版下载。"