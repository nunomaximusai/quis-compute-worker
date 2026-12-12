<#
 Indomitus worker auto-update (Windows PowerShell 5.1). Pulls the latest worker files from our repo.
 Safe by design: downloads to temp, rejects empty/404 content, keeps a .bak of every replaced file,
 then compiles the Python files and ROLLS BACK if the new code does not compile. Offline = keeps local copy.
 It never touches LAUNCH-WORKER-PANEL.bat / INSTALL-FULL-CUDA-ON-PC.bat (a running .bat must not be overwritten).
#>
$ErrorActionPreference = 'Stop'
$Base = 'https://raw.githubusercontent.com/nunomaximusai/indomitus-compute-worker/main'
$Dir = Split-Path -Parent $PSCommandPath
$Files = 'worker_control.py','vram_guard.py','start-david-worker.bat','stop-david-worker.bat','diagnose-david-worker.bat','specs-beacon.ps1','secure-firewall.ps1','update-worker.ps1','DAVID_README.txt'
$changed = @(); $failed = @()
foreach ($f in $Files) {
  try {
    $tmp = Join-Path $env:TEMP ("indomitus-upd-" + $f)
    Invoke-WebRequest -UseBasicParsing -Uri "$Base/$f" -OutFile $tmp -TimeoutSec 8
    $new = [IO.File]::ReadAllBytes($tmp)
    $head = [Text.Encoding]::ASCII.GetString($new, 0, [Math]::Min(12, $new.Length))
    if ($new.Length -lt 20 -or $head -like '404:*') { throw 'empty or 404' }
    $dest = Join-Path $Dir $f
    $old = if (Test-Path $dest) { [IO.File]::ReadAllBytes($dest) } else { $null }
    if ($old -and [Convert]::ToBase64String($old) -eq [Convert]::ToBase64String($new)) { Remove-Item $tmp; continue }
    if ($old) { Copy-Item $dest "$dest.bak" -Force }
    Move-Item $tmp $dest -Force
    $changed += $f
  } catch { $failed += $f }
}
# compile check + rollback
$py = (Get-Command py.exe -ErrorAction SilentlyContinue).Source
if ($py -and ($changed | Where-Object { $_ -like '*.py' })) {
  foreach ($f in ($changed | Where-Object { $_ -like '*.py' })) {
    & $py -B -c "import ast,sys; ast.parse(open(sys.argv[1],encoding='utf-8').read())" (Join-Path $Dir $f) 2>$null
    if ($LASTEXITCODE -ne 0) {
      Write-Host "[update] $f failed to compile - rolled back"
      if (Test-Path "$Dir\$f.bak") { Copy-Item "$Dir\$f.bak" "$Dir\$f" -Force }
    }
  }
}
if ($changed.Count) { Write-Host "[update] updated: $($changed -join ', ')" } else { Write-Host '[update] already up to date' }
if ($failed.Count -eq $Files.Count) { Write-Host '[update] offline - using local copy' }
"$(Get-Date -Format s) changed=[$($changed -join ',')] failed=[$($failed -join ',')]" | Add-Content (Join-Path $Dir 'update.log')
