@echo off
rem Repo-relative. The pinned C:\Astra\ASTRA_virgin_start_FINAL path died
rem with the move, and its raw \a bytes had already been eaten as BEL (0x07),
rem so the line named "FINALstra_virgin" and "toolsudition_adapter.py".
cd /d "%~dp0.."
if not exist "logs" mkdir "logs"
".venv\Scripts\python.exe" tools\audition_adapter.py --report >> logs\night_train.log 2>&1
