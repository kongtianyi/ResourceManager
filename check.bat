@echo off
REM 一键门禁：语法编译 + 单元测试。提交/打包前跑一遍。
cd /d %~dp0

echo [1/2] 语法编译...
python -m compileall -q main.py picsort
if errorlevel 1 (
    echo 编译失败！
    exit /b 1
)

echo [2/2] 单元测试...
python -m pytest tests -q
if errorlevel 1 (
    echo 测试未通过！
    exit /b 1
)

echo.
echo ======= 全部检查通过 =======
