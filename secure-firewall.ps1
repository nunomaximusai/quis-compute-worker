<#
 Indomitus worker firewall guard (Windows PowerShell 5.1).
 The llama.cpp RPC server has NO authentication, so we restrict WHO can reach it at the firewall:
   allowed = this PC's local subnet + Tailscale (100.64.0.0/10) ONLY, on TCP 50052-50054.
 Usage:
   secure-firewall.ps1 -Check   exit 0 if protected, 1 if not (no admin needed)
   secure-firewall.ps1          apply (asks for admin via the normal Windows UAC prompt)
 It only touches firewall rules for ports 50052-50054 and any rule for rpc-server.exe / ggml-rpc-server.exe.
#>
param([switch]$Check)
$ErrorActionPreference = 'Stop'
$RuleName = 'Indomitus Worker (LAN + Tailscale only)'
$Ports = '50052-50054'
$Scope = @('LocalSubnet', '100.64.0.0/10')

function Get-BroadRpcRules {
  # rules that would let anyone reach the exe, e.g. the "Allow access" popup Windows shows on first run
  $out = @()
  foreach ($r in (Get-NetFirewallRule -Direction Inbound -Action Allow -Enabled True -ErrorAction SilentlyContinue)) {
    if ($r.DisplayName -eq $RuleName) { continue }
    $app = $r | Get-NetFirewallApplicationFilter -ErrorAction SilentlyContinue
    $addr = $r | Get-NetFirewallAddressFilter -ErrorAction SilentlyContinue
    $isRpc = $app -and $app.Program -match 'rpc-server\.exe$'
    $port = $r | Get-NetFirewallPortFilter -ErrorAction SilentlyContinue
    $onPorts = $port -and ("$($port.LocalPort)" -match '5005[234]')
    if (($isRpc -or $onPorts) -and ("$($addr.RemoteAddress)" -eq 'Any')) { $out += $r }
  }
  return $out
}

function Test-Protected {
  $rule = Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue
  if (-not $rule -or $rule.Enabled -ne 'True') { return $false }
  $addr = $rule | Get-NetFirewallAddressFilter
  $ra = @($addr.RemoteAddress)
  if (-not ($ra -contains 'LocalSubnet') -or -not (($ra -join ',') -match '100\.64\.0\.0')) { return $false }
  if ((Get-BroadRpcRules).Count -gt 0) { return $false }
  return $true
}

if ($Check) {
  if (Test-Protected) { Write-Host 'Firewall: protected (LAN + Tailscale only).'; exit 0 }
  Write-Host 'Firewall: NOT protected.'; exit 1
}

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
  Write-Host 'Asking Windows for permission to set the firewall rule (click Yes on the prompt)...'
  $p = Start-Process powershell -Verb RunAs -Wait -PassThru -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
  if (Test-Protected) { Write-Host 'Firewall: protected.'; exit 0 } else { Write-Host 'Firewall rule was not applied.'; exit 1 }
}

foreach ($r in (Get-BroadRpcRules)) { Write-Host "Removing too-open rule: $($r.DisplayName)"; Remove-NetFirewallRule -Name $r.Name }
Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName $RuleName -Direction Inbound -Action Allow -Protocol TCP -LocalPort 50052,50053,50054 `
  -RemoteAddress $Scope -Profile Any -Description 'Indomitus compute worker: only this subnet and Tailscale may connect.' | Out-Null
if (Test-Protected) { Write-Host 'DONE: worker ports reachable from your LAN and Tailscale only.'; exit 0 }
Write-Host 'Could not verify the rule.'; exit 1
