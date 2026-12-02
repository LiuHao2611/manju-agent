# 批量把本次调试产物标记为 .to-delete（用户自行删除，AI 不直接删）
$ErrorActionPreference = 'Continue'
$patts = @('_diag_*.py', '_diag_*.mjs', '_diag_*.out.txt', '_ps_status.ps1', '_restart_backend.ps1', '_smoke.json', '_verify_out.txt')
foreach ($p in $patts) {
    Get-ChildItem $p -ErrorAction SilentlyContinue | ForEach-Object {
        Rename-Item $_.FullName ($_.Name + '.to-delete') -Force
        Write-Host ('marked: ' + $_.Name)
    }
}
Write-Host 'done'
