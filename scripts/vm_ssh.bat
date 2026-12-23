@echo off
REM ---------------------------------------------------------------------
REM Runs one command on the production server, in the stack folder:
REM   call "%~dp0vm_ssh.bat" "sudo docker compose -f docker-compose.relay.yml ps"
REM Needs the server key %USERPROFILE%\.ssh\oci_amphive. The server's host
REM key is pinned in deploy\config\prod_known_hosts: any other machine is
REM refused.
REM ---------------------------------------------------------------------
setlocal
set "VM_KEY=%USERPROFILE%\.ssh\oci_amphive"
if not exist "%VM_KEY%" (
    echo ERROR: SSH key "%VM_KEY%" not found. See deploy\docs\new_device_setup.md.
    exit /b 1
)
ssh -i "%VM_KEY%" -o IdentitiesOnly=yes -o "UserKnownHostsFile='%~dp0..\deploy\config\prod_known_hosts'" -o StrictHostKeyChecking=yes -o ConnectTimeout=15 ubuntu@mqtt.amphive.app "cd /home/ubuntu/amphive-relay && %~1"
exit /b %ERRORLEVEL%
