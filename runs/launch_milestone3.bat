@echo off
cd /d "C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra"
set ASTRA_APPRENTICE_AUTOCOMPLETE=0
set ASTRA_ADAPTER_LOAD=1
set PYTHONPATH=C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra
set PYTHONUNBUFFERED=1
set PYTHONIOENCODING=utf-8
echo [milestone] starting %DATE% %TIME%
call "C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra\run_astra.bat"
echo [milestone] exit=%ERRORLEVEL% %DATE% %TIME%
