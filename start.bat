@echo off
cd /d "%~dp0"
backend\.venv\Scripts\python.exe scripts\manage.py start
