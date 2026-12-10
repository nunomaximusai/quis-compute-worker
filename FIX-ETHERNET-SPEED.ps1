# Run elevated (use FIX-ETHERNET-SPEED.bat). Safe, reversible NIC tuning for the Realtek 2.5GbE adapter.
param([string]$Name = 'Ethernet')
if (-not (Get-NetAdapter -Name $Name -ErrorAction SilentlyContinue)) { throw "Adapter '$Name' not found" }

function Show-Link {
    $a = Get-NetAdapter -Name $Name
    "{0}: {1}  FullDuplex={2}  Status={3}" -f $Name, $a.LinkSpeed, $a.FullDuplex, $a.Status
}

"== BEFORE =="; Show-Link

# Features that let Realtek drop the link to 100M / save power.
$props = @{
    'Green Ethernet'            = 'Disabled'
    'Gigabit Lite'              = 'Disabled'
    'Power Saving Mode'         = 'Disabled'
    'Energy-Efficient Ethernet' = 'Disabled'
    'Energy Efficient Ethernet' = 'Disabled'
    '2.5G Lite'                 = 'Disabled'
    'Advanced EEE'              = 'Disabled'
    'Speed & Duplex'            = 'Auto Negotiation'   # never force 1G/2.5G; they require auto-negotiation
}
foreach ($k in $props.Keys) {
    try { Set-NetAdapterAdvancedProperty -Name $Name -DisplayName $k -DisplayValue $props[$k] -ErrorAction Stop; "set  $k = $($props[$k])" }
    catch { "skip $k ($($_.Exception.Message))" }
}

# Keep Windows from powering the NIC down.
try { Disable-NetAdapterPowerManagement -Name $Name -NoRestart -ErrorAction Stop } catch { "skip power-mgmt: $($_.Exception.Message)" }

# The worker RPC ports are unauthenticated: only accept LAN + Tailscale, never the Public internet / Radmin.
$rules = @(Get-NetFirewallRule -DisplayName 'ggml-rpc-server' -ErrorAction SilentlyContinue)
if ($rules.Count -gt 0) {
    try {
        # Windows' auto-created rules use EdgeTraversal=DeferToUser, which cannot be combined with a remote-address scope.
        $rules | Set-NetFirewallRule -EdgeTraversalPolicy Block -RemoteAddress 'LocalSubnet','100.64.0.0/10' -ErrorAction Stop
        "firewall: $($rules.Count) ggml-rpc-server rules limited to LocalSubnet + Tailscale"
    } catch { "WARN: firewall scoping FAILED: $($_.Exception.Message)" }
} else { 'WARN: no ggml-rpc-server firewall rule found; nothing scoped' }

Restart-NetAdapter -Name $Name
foreach ($i in 1..30) { if ((Get-NetAdapter -Name $Name).Status -eq 'Up') { break }; Start-Sleep -Seconds 1 }; Start-Sleep -Seconds 3
"== AFTER =="; Show-Link
$a = Get-NetAdapter -Name $Name
if ($a.LinkSpeed -match '^(10|100) Mbps') {
    "STILL $($a.LinkSpeed): settings are not the cause. This is the cable/port: replace the patch cable with a known-good Cat5e/Cat6,"
    "try another switch/router port, and re-run. (A single damaged pair makes auto-negotiation fall back to 100 Mbps.)"
}
"Verify: ping -n 20 192.168.1.254   and   iperf3 -c <main-pc-lan-ip> -P 4  (main PC runs: iperf3 -s)"

