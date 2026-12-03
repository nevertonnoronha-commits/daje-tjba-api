@echo off
cd /d "%~dp0"
where python >nul 2>&1 || (echo Python nao encontrado. Instale em python.org && pause && exit /b 1)
python -m pip install -q -r requirements.txt
python api.py
pause
