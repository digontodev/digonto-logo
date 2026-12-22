# =============================================================================
#  Digonto Sync hub - install on Windows 10/11 (Intel/AMD or ARM).
#  Easiest: download install.cmd from the Releases page and double-click it. Or in PowerShell:
#     irm https://github.com/digontodev/digonto-sync/releases/latest/download/install.ps1 | iex
#  Remove (your synced files stay):  & ([scriptblock]::Create((irm .../install.ps1))) remove
#  The hub starts when you sign in and runs in the background (no window).
# =============================================================================
param([string]$Action = "install")
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Repo = "digontodev/digonto-sync"
$Data = Join-Path $env:LOCALAPPDATA "Digonto Sync Hub"
$App  = Join-Path $Data "app"
$Task = "Digonto Sync hub"
function Say($t) { Write-Host "==> $t" -ForegroundColor Magenta }

if ($Action -eq "remove") {
  Unregister-ScheduledTask -TaskName $Task -Confirm:$false -ErrorAction SilentlyContinue
  Get-Process digonto-sync-hub, syncthing -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$App*" } | Stop-Process -Force
  Remove-Item -Recurse -Force $App -ErrorAction SilentlyContinue
  Say "Removed the hub. Your files are still in $env:USERPROFILE\DigontoSync, its settings in $Data."
  return
}

$arm = ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") -or ($env:PROCESSOR_ARCHITEW6432 -eq "ARM64")
$A = if ($arm) { "arm64" } else { "x64" }
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("dgsh-" + [guid]::NewGuid())
New-Item -ItemType Directory $tmp | Out-Null
try {
  Say "Digonto Sync hub for Windows $A (newest release)"
  $z = Join-Path $tmp "hub.zip"
  Invoke-WebRequest "https://github.com/$Repo/releases/latest/download/digonto-sync-hub-windows-$A.zip" -OutFile $z -UseBasicParsing
  $want = ((Invoke-WebRequest "https://github.com/$Repo/releases/latest/download/digonto-sync-hub-windows-$A.zip.sha256" -UseBasicParsing).Content -split '\s+')[0]
  if ((Get-FileHash $z -Algorithm SHA256).Hash -ne $want.ToUpper()) { throw "download damaged (checksum)" }

  Say "The sync engine (Syncthing, official release, checked)"
  $rel = Invoke-RestMethod "https://api.github.com/repos/syncthing/syncthing/releases/latest" -UseBasicParsing
  $V = $rel.tag_name.TrimStart("v")
  $sa = if ($arm) { "arm64" } else { "amd64" }
  $sn = "syncthing-windows-$sa-v$V.zip"
  $sz = Join-Path $tmp "st.zip"
  Invoke-WebRequest "https://github.com/syncthing/syncthing/releases/download/v$V/$sn" -OutFile $sz -UseBasicParsing
  $sums = (Invoke-WebRequest "https://github.com/syncthing/syncthing/releases/download/v$V/sha256sum.txt.asc" -UseBasicParsing).Content
  $line = ($sums -split "`n") | Where-Object { $_ -match [regex]::Escape($sn) + '\s*$' } | Select-Object -First 1
  if (-not $line -or (Get-FileHash $sz -Algorithm SHA256).Hash -ne ($line -split '\s+')[0].ToUpper()) { throw "Syncthing download damaged (checksum)" }

  Unregister-ScheduledTask -TaskName $Task -Confirm:$false -ErrorAction SilentlyContinue
  Get-Process digonto-sync-hub, syncthing -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$App*" } | Stop-Process -Force
  Start-Sleep 1
  Remove-Item -Recurse -Force $App -ErrorAction SilentlyContinue
  New-Item -ItemType Directory -Force (Join-Path $App "engine") | Out-Null
  Expand-Archive $z -DestinationPath $tmp -Force
  Copy-Item (Join-Path $tmp "digonto-sync-hub\*") $App -Recurse -Force
  Expand-Archive $sz -DestinationPath $tmp -Force
  Copy-Item (Join-Path $tmp "syncthing-windows-$sa-v$V\syncthing.exe") (Join-Path $App "engine\syncthing.exe") -Force

  Say "Start with Windows (when you sign in), firewall"
  $exe = Join-Path $App "digonto-sync-hub.exe"
  $act = New-ScheduledTaskAction -Execute $exe
  $trg = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
  $set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
  Register-ScheduledTask -TaskName $Task -Action $act -Trigger $trg -Settings $set -Description "Digonto Sync hub: panel :8090, devices join on :8091" | Out-Null
  # incoming connections from the home network only (the one admin step: Windows asks once)
  $fw = "New-NetFirewallRule -DisplayName 'Digonto Sync hub' -Direction Inbound -Program '$exe' -Action Allow -Profile Private,Domain -ErrorAction SilentlyContinue | Out-Null; " +
        "New-NetFirewallRule -DisplayName 'Digonto Sync engine' -Direction Inbound -Program '$(Join-Path $App 'engine\syncthing.exe')' -Action Allow -Profile Private,Domain -ErrorAction SilentlyContinue | Out-Null"
  try { Start-Process powershell -Verb RunAs -WindowStyle Hidden -Wait -ArgumentList "-NoProfile -Command $fw" } catch { Write-Host "   (no firewall rule - Windows will ask when the first device connects)" }
  Start-ScheduledTask -TaskName $Task

  Say "Starting ..."
  $names = Join-Path $Data "hub.names"
  for ($i = 0; $i -lt 60 -and -not (Test-Path $names); $i++) { Start-Sleep 1 }
  Start-Sleep 2
  $ip = (Get-Content $names -ErrorAction SilentlyContinue | Where-Object { $_ -notlike "127.*" } | Select-Object -First 1)
  if (-not $ip) { $ip = "<this PC's address>" }
  $codeFile = Join-Path $Data "setup-code.txt"
  Write-Host ""
  Say "Digonto Sync hub is running."
  Write-Host "   Panel:         https://${ip}:8090   (your browser warns once: the hub uses its own certificate)"
  if (Test-Path $codeFile) { Write-Host "   Setup code:    $((Get-Content $codeFile).Trim())   (make your admin account in the panel)" }
  Write-Host "   Synced folder: $env:USERPROFILE\DigontoSync"
  Write-Host "   Add devices:   install the Digonto Sync app (Windows, Mac, Linux, Android) and type $ip"
  Write-Host "   Your network must be set to 'Private' in Windows (Settings > Network) for other devices to reach the hub."
} finally {
  Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}
