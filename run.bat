@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYEXE=python"
py -V >nul 2>nul && set "PYEXE=py"
py -3.11 -V >nul 2>nul && set "PYEXE=py -3.11"
echo Using %PYEXE%
%PYEXE% main.py
pause
