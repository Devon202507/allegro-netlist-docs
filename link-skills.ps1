#
# link-skills.ps1 — 把 ~/.agents/skills 下的 skill 同步链接到其他 agent 的 skills 目录
# 用法：右键“使用 PowerShell 运行”，或 pwsh -File link-skills.ps1
#   -WithoutPause  不等待按键（用于计划任务/自动化）
#   -Name <skill名>  只处理指定 skill（可重复）
#
# 设计原则：
#   1. 真身永远在 $env:USERPROFILE\.agents\skills\<name>\，各 agent 目录下只放 Junction
#   2. 幂等：已存在且指向正确则跳过；指向错误会报错并跳过（不自动覆盖，避免误删）
#   3. 不处理隐藏目录（.rollback-*、.tmp-* 等是安装器备份）
#

param(
    [switch]$WithoutPause,
    [string[]]$Name
)

$ErrorActionPreference = 'Stop'

$SourceRoot = Join-Path $env:USERPROFILE '.agents\skills'

# 各 agent 的用户级 skills 目录；不存在则跳过（说明没装该 agent）
$TargetRoots = @(
    (Join-Path $env:USERPROFILE '.claude\skills'),
    (Join-Path $env:USERPROFILE '.workbuddy-ai\skills'),
    (Join-Path $env:USERPROFILE '.codebuddy\skills')
)

Write-Host ''
Write-Host '=== Skill 跨 agent 链接工具 ===' -ForegroundColor Cyan
Write-Host ("源目录: {0}" -f $SourceRoot)

if (-not (Test-Path -LiteralPath $SourceRoot)) {
    Write-Host "源目录不存在: $SourceRoot" -ForegroundColor Red
    if (-not $WithoutPause) { [void](Read-Host '按回车退出') }
    exit 1
}

$skillDirs = Get-ChildItem -LiteralPath $SourceRoot -Directory -Force |
    Where-Object { $_.Name -notlike '.*' -and (Test-Path -LiteralPath (Join-Path $_.FullName 'SKILL.md')) }

if ($Name) {
    $skillDirs = $skillDirs | Where-Object { $Name -contains $_.Name }
}

if (-not $skillDirs) {
    Write-Host '没有找到可链接的 skill。' -ForegroundColor Yellow
    if (-not $WithoutPause) { [void](Read-Host '按回车退出') }
    exit 0
}

$created = 0; $skipped = 0; $warned = 0

foreach ($root in $TargetRoots) {
    if (-not (Test-Path -LiteralPath $root)) {
        Write-Host ''
        Write-Host ("[跳过] {0} 不存在（未安装该 agent）" -f $root) -ForegroundColor DarkGray
        continue
    }
    Write-Host ''
    Write-Host ("--- {0} ---" -f $root) -ForegroundColor White

    foreach ($skill in $skillDirs) {
        $link = Join-Path $root $skill.Name
        $src  = Join-Path $SourceRoot $skill.Name

        if (Test-Path -LiteralPath $link) {
            $item = Get-Item -LiteralPath $link -Force
            $isJunction = $item.LinkType -eq 'Junction'
            # Target 可能带尾部反斜杠，也可能返回数组，统一规范化后比较（忽略大小写）
            $targets = @($item.Target) | ForEach-Object { $_.TrimEnd('\') }
            if ($isJunction -and ($targets -contains $src.TrimEnd('\'))) {
                Write-Host ("  [ok]   {0}（已存在）" -f $skill.Name) -ForegroundColor DarkGray
                $skipped++
            } else {
                Write-Host ("  [!]    {0} 已存在但不是指向源目录的链接，跳过 -> {1}" -f $skill.Name, ($targets -join ';')) -ForegroundColor Yellow
                $warned++
            }
            continue
        }

        try {
            New-Item -ItemType Junction -Path $link -Target $src | Out-Null
            Write-Host ("  [新建] {0}" -f $skill.Name) -ForegroundColor Green
            $created++
        }
        catch {
            Write-Host ("  [失败] {0}: {1}" -f $skill.Name, $_.Exception.Message) -ForegroundColor Red
            $warned++
        }
    }
}

Write-Host ''
Write-Host ("完成：新建 {0}，已存在 {1}，异常 {2}" -f $created, $skipped, $warned)
if (-not $WithoutPause) { [void](Read-Host '按回车退出') }
