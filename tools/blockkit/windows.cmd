@echo off
setlocal
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
for /f "usebackq delims=" %%i in (`"%VSWHERE%" -latest -products * -property installationPath`) do set "VS=%%i"
call "%VS%\VC\Auxiliary\Build\vcvars64.bat" || exit /b 1
where clang-cl >nul 2>nul || set "PATH=%VS%\VC\Tools\Llvm\x64\bin;%PATH%"
python tools\blockkit\run.py build
