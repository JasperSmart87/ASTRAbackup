@echo off
cd /d "C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra"
set ASTRA_APPRENTICE_AUTOCOMPLETE=0
set ASTRA_ADAPTER_LOAD=1
set PYTHONPATH=C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra
echo [milestone] starting %DATE% %TIME% > "C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra\runs\milestone_20260801_143040.log"
call "C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra\run_astra.bat" >> "C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra\runs\milestone_20260801_143040.log" 2>&1
echo [milestone] exit=%ERRORLEVEL% %DATE% %TIME% >> "C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra\runs\milestone_20260801_143040.log"
