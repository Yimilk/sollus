@echo off
cd /d "%~dp0"
if exist "D:\program\python\python\pythonw.exe" (
  start "" "D:\program\python\python\pythonw.exe" "%~dp0yiluo_pet2.py"
) else (
  start "" pythonw "%~dp0yiluo_pet2.py"
)
