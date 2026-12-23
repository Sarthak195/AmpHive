@echo off
echo Stopping the stack on the server...
echo NOTE: this takes the site down and disconnects every gateway from the MQTT broker.
call "%~dp0vm_ssh.bat" "sudo docker compose -f docker-compose.relay.yml stop"
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
