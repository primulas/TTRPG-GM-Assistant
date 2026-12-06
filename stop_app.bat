@echo off
title "Stop TTRPG GM Assistant"
echo Stopping any running TTRPG GM Assistant process on port 8000...
powershell -NoProfile -Command "$conns = Get-NetTCPConnection -LocalPort 8000 -ErrorAction SilentlyContinue; if ($conns) { $pids = $conns | Select-Object -ExpandProperty OwningProcess -Unique; foreach ($p in $pids) { try { Stop-Process -Id $p -Force -ErrorAction Stop; Write-Host \"Terminated process PID $p on port 8000.\" } catch { Write-Warning \"Failed to terminate PID $p: $_\" } } } else { Write-Host 'No running process found on port 8000.' }"
echo Done.
timeout /t 3
