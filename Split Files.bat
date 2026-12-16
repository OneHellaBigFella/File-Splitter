@echo off
uv run --script "%~dp0gui.py"
if errorlevel 1 pause
