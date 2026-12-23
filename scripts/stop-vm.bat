@echo off
echo The server cannot be stopped from this PC. It is started and stopped in
echo the Oracle console (region ap-mumbai-1, instance amphive-micro):
echo   https://cloud.oracle.com/compute/instances
echo NOTE: stopping it takes the whole service down, the MQTT broker that every
echo       gateway is connected to included.
pause
exit /b 1
