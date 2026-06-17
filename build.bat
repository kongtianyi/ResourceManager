@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYEXE=python"
py -V >nul 2>nul && set "PYEXE=py"
py -3.11 -V >nul 2>nul && set "PYEXE=py -3.11"
echo Using %PYEXE%

%PYEXE% -m pip install pyinstaller

rem onedir 比 onefile 更适合 torch/onnxruntime（启动快、dll 问题少）
%PYEXE% -m PyInstaller --noconfirm --clean --onedir --windowed ^
  --name PicSort ^
  --collect-all insightface ^
  --collect-all open_clip ^
  --collect-all onnxruntime ^
  --collect-data pillow_heif ^
  --collect-submodules torch ^
  main.py

echo.
echo 若提示缺少 torch / onnxruntime 的 dll：
echo   - 确保已 pip 安装 CUDA 版 torch 与 onnxruntime-gpu、nvidia-cudnn-cu12 等；
echo   - 必要时改用 --collect-all torch（体积更大但更稳）。
echo 产物： dist\PicSort\PicSort.exe
echo （AI 模型权重不打包，首次运行联网下载并缓存到用户目录。）
pause
