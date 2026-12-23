@echo off
echo Starting the stack on the server...
call "%~dp0vm_ssh.bat" "sudo docker compose -f docker-compose.relay.yml up -d"
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
