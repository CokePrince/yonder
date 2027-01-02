<#
.SYNOPSIS
    交互式本地启动脚本快捷入口
#>
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$target = Join-Path $root 'start-test.ps1'
if (Test-Path $target) {
    & $target @args
} else {
    Write-Error "未找到根目录启动脚本 $target"
}
