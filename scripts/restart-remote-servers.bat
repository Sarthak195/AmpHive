@echo off
echo Restarting the stack on the server...
call "%~dp0vm_ssh.bat" "sudo docker compose -f docker-compose.relay.yml restart"
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
