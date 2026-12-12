<#
 Indomitus specs beacon (Windows PowerShell 5.1, no install, no admin).
   -Once            print this PC's hardware specs as JSON and exit (used by the HUD for the local PC)
   (no switch)      serve the same JSON on TCP :50054 (GET /specs) so the Indomitus HUD can read it over LAN/Tailscale
 Reports ONLY hardware: CPU, RAM, GPU, board, disks (model/size/free), OS build. No hostname, username, serials, IPs or files.
 Read-only. Stop it with stop-david-worker.bat. Windows may ask once to allow it through the firewall (Private networks).
#>
param([switch]$Once, [int]$Port = 50054)
$ErrorActionPreference = 'SilentlyContinue'

function Get-Gpus {
  $list = @()
  $nv = Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue
  if ($nv) {
    $q = & $nv.Source --query-gpu=name,memory.total,memory.used,driver_version,temperature.gpu,power.limit,utilization.gpu --format=csv,noheader,nounits 2>$null
    foreach ($l in @($q)) { $p = $l -split ',\s*'; if ($p.Count -ge 7) { $list += [ordered]@{ name=$p[0]; vram_mb=[int]$p[1]; vram_used_mb=[int]$p[2]; driver=$p[3]; temp_c=[int]$p[4]; power_limit_w=$p[5]; util_pct=[int]$p[6]; vendor='NVIDIA' } } }
  }
  if (-not $list.Count) {
    # AdapterRAM is capped at 4 GB; the registry qword holds the real VRAM size
    $cls = 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}'
    $sizes = @{}
    Get-ChildItem $cls | Where-Object { $_.PSChildName -match '^\d{4}$' } | ForEach-Object {
      $dd = (Get-ItemProperty $_.PSPath).DriverDesc; $m = (Get-ItemProperty $_.PSPath).'HardwareInformation.qwMemorySize'
      if ($dd -and $m) { $sizes[$dd] = [int64]$m }
    }
    foreach ($g in Get-CimInstance Win32_VideoController) {
      $mb = if ($sizes.ContainsKey($g.Name)) { [int]($sizes[$g.Name] / 1MB) } else { [int]($g.AdapterRAM / 1MB) }
      $list += [ordered]@{ name=$g.Name; vram_mb=$mb; driver=$g.DriverVersion; vendor=$g.AdapterCompatibility }
    }
  }
  return $list
}

function Get-Specs {
  $cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
  $mem = @(Get-CimInstance Win32_PhysicalMemory)
  $os  = Get-CimInstance Win32_OperatingSystem
  $bb  = Get-CimInstance Win32_BaseBoard | Select-Object -First 1
  $ramType = switch ([int]($mem[0].SMBIOSMemoryType)) { 34 {'DDR5'} 26 {'DDR4'} 24 {'DDR3'} default { "type$($mem[0].SMBIOSMemoryType)" } }
  [ordered]@{
    generated_at = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    cpu   = [ordered]@{ name=($cpu.Name -replace '\s+',' ').Trim(); cores=$cpu.NumberOfCores; threads=$cpu.NumberOfLogicalProcessors; max_mhz=$cpu.MaxClockSpeed }
    ram   = [ordered]@{ total_gb=[math]::Round(($mem | Measure-Object Capacity -Sum).Sum / 1GB); sticks=$mem.Count; type=$ramType; speed_mts=($mem | Select-Object -First 1).ConfiguredClockSpeed
                        free_gb=[math]::Round($os.FreePhysicalMemory / 1MB, 1) }
    gpus  = @(Get-Gpus)
    board = "$($bb.Manufacturer) $($bb.Product)".Trim()
    os    = [ordered]@{ name=$os.Caption; build=$os.BuildNumber; uptime_h=[math]::Round(((Get-Date) - $os.LastBootUpTime).TotalHours, 1) }
    disks = @(Get-PhysicalDisk | ForEach-Object { [ordered]@{ model=$_.FriendlyName; type="$($_.MediaType)"; size_gb=[math]::Round($_.Size / 1GB) } })
    volumes = @(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | ForEach-Object { [ordered]@{ drive=$_.DeviceID; size_gb=[math]::Round($_.Size / 1GB); free_gb=[math]::Round($_.FreeSpace / 1GB) } })
  }
}

if ($Once) { Get-Specs | ConvertTo-Json -Depth 6 -Compress; return }

$listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Any, $Port)
$listener.Start()
Write-Host "Indomitus specs beacon on :$Port (hardware info only). Close this window or run stop-david-worker.bat to stop."
$cache = $null; $cacheAt = [datetime]::MinValue
while ($true) {
  $client = $listener.AcceptTcpClient()
  try {
    $rip = ([System.Net.IPEndPoint]$client.Client.RemoteEndPoint).Address
    if ($rip.IsIPv4MappedToIPv6) { $rip = $rip.MapToIPv4() }
    $o = $rip.GetAddressBytes()
    $ok = [System.Net.IPAddress]::IsLoopback($rip) -or $o[0] -eq 10 -or ($o[0] -eq 192 -and $o[1] -eq 168) -or ($o[0] -eq 172 -and $o[1] -ge 16 -and $o[1] -le 31) -or ($o[0] -eq 100 -and $o[1] -ge 64 -and $o[1] -le 127) -or ($o[0] -eq 169 -and $o[1] -eq 254)
    if (-not $ok) { $client.Close(); continue }
    $client.ReceiveTimeout = 3000
    $stream = $client.GetStream()
    $buf = New-Object byte[] 2048; [void]$stream.Read($buf, 0, $buf.Length)
    if (((Get-Date) - $cacheAt).TotalSeconds -gt 10) { $cache = Get-Specs | ConvertTo-Json -Depth 6 -Compress; $cacheAt = Get-Date }
    $body = [Text.Encoding]::UTF8.GetBytes($cache)
    $head = [Text.Encoding]::ASCII.GetBytes("HTTP/1.1 200 OK`r`nContent-Type: application/json`r`nContent-Length: $($body.Length)`r`nConnection: close`r`n`r`n")
    $stream.Write($head, 0, $head.Length); $stream.Write($body, 0, $body.Length); $stream.Flush()
  } catch {} finally { $client.Close() }
}
