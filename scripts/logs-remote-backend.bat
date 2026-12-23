@echo off
echo Streaming backend logs from the server (Ctrl+C to stop)...
call "%~dp0vm_ssh.bat" "sudo docker compose -f docker-compose.relay.yml logs -f --tail=200 backend"
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
