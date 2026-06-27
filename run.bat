@echo off
setlocal
cd /d %~dp0
call conda activate linkerhand
python -m life_server --host 127.0.0.1 --port 18080
