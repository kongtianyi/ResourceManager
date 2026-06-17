@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYEXE=python"
py -V >nul 2>nul && set "PYEXE=py"
py -3.11 -V >nul 2>nul && set "PYEXE=py -3.11"
echo Using %PYEXE% > build_log.txt

%PYEXE% -m pip install pyinstaller >> build_log.txt 2>&1

echo === building (slim) === >> build_log.txt
rem 注意：matplotlib / tkinter 不能排除（insightface 的 face3d 会 import matplotlib）
%PYEXE% -m PyInstaller --noconfirm --clean --onedir --windowed ^
  --name PicSort ^
  --collect-all insightface ^
  --collect-all open_clip ^
  --collect-all onnxruntime ^
  --collect-all pillow_heif ^
  --collect-all torch ^
  --collect-all nvidia.cudnn ^
  --collect-all nvidia.cublas ^
  --collect-all nvidia.cuda_runtime ^
  --collect-all nvidia.cuda_nvrtc ^
  --exclude-module tensorflow ^
  --exclude-module tensorflow_intel ^
  --exclude-module keras ^
  --exclude-module tensorboard ^
  --exclude-module IPython ^
  --exclude-module jupyter ^
  --exclude-module notebook ^
  --exclude-module pandas ^
  --exclude-module pytest ^
  --exclude-module pydot ^
  --exclude-module numba ^
  main.py >> build_log.txt 2>&1

echo BUILD_EXIT=%errorlevel% >> build_log.txt
echo DONE >> build_log.txt
echo Done. See build_log.txt
pause
