# @name: env-reach
# @description: Test-NetConnection to the DEV hosts and ports from the audit config, from the jumpbox or CloudPC
# @usage: env-reach [-Config engagements\aaalife\audit\dev.toml]
# @when: first thing on a new machine or after a VPN/firewall change, before blaming the application
# @tags: environment, network, windows
# @platform: windows
param([string]$Config = "engagements\aaalife\audit\dev.toml")
# Read-only. Takes host names from the [vars] table; never reads or prints credentials.
$vars = @{}
$inVars = $false
foreach ($line in Get-Content $Config) {
    if ($line -match '^\s*\[vars\]') { $inVars = $true; continue }
    if ($line -match '^\s*\[') { $inVars = $false }
    if ($inVars -and $line -match '^\s*(\w+)\s*=\s*"([^"]*)"') { $vars[$Matches[1]] = $Matches[2] }
}
$https = if ($vars.https_port) { [int]$vars.https_port } else { 9443 }
$targets = @(
    @{ Name = "app";             Host = $vars.app;             Port = $https },
    @{ Name = "vip_batch";       Host = $vars.vip_batch;       Port = 443 },
    @{ Name = "vip_interactive"; Host = $vars.vip_interactive; Port = 443 },
    @{ Name = "db";              Host = $vars.db;              Port = 1433 },
    @{ Name = "pfish (SMB)";     Host = $vars.pfish;           Port = 445 }
)
$fail = 0
foreach ($t in $targets) {
    if (-not $t.Host) { Write-Host ("{0,-16} (not set in {1})" -f $t.Name, $Config); continue }
    $r = Test-NetConnection -ComputerName $t.Host -Port $t.Port -WarningAction SilentlyContinue
    $ok = $r.TcpTestSucceeded
    if (-not $ok) { $fail++ }
    Write-Host ("{0,-16} {1,-40} {2,5}  {3}" -f $t.Name, $t.Host, $t.Port, $(if ($ok) { "open" } else { "CLOSED" }))
}
exit [int]($fail -gt 0)
