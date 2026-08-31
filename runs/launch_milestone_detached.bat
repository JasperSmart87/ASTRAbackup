@echo off
cd /d "C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra"
set ASTRA_APPRENTICE_AUTOCOMPLETE=0
set ASTRA_ADAPTER_LOAD=1
set PYTHONUNBUFFERED=1
set PYTHONIOENCODING=utf-8
set PYTHONPATH=C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra
set ASTRA_MODELS_ROOT=C:\Astra\ASTRA_virgin_start_FINAL\astra_virgin\models
set ASTRA_ARCHITECT_MODEL_PATH=C:\Astra\ASTRA_virgin_start_FINAL\astra_virgin\models\qwen2.5-coder-7b
set ASTRA_REPENG_MODEL_PATH=C:\Astra\ASTRA_virgin_start_FINAL\astra_virgin\models\qwen2.5-1.5b
set ASTRA_ARCHITECT_LOCAL=1
set ASTRA_ARCHITECT_LOCAL_ALL=1
set ASTRA_REPENG_DEVICE=cpu
set ASTRA_EMBED_LOCAL=1
set ASTRA_EMBED_DIM=768
set ASTRA_VISION_LOCAL=1
set ASTRA_VISION_MODEL_PATH=C:\Astra\ASTRA_virgin_start_FINAL\astra_virgin\models\qwen2-vl-2b
set ASTRA_VISION_DEVICE=cuda
set ASTRA_SEE_MIN_INTERVAL=6
set ASTRA_VISION_TIMEOUT_S=60
set ASTRA_VISION_EVICT_ARCHITECT=1
set ASTRA_ARCHITECT_KEEP_RESIDENT=1
set PYTORCH_CUDA_ALLOC_CONF=max_split_size_mb:128
echo [milestone-detached] starting %DATE% %TIME% > "C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra\runs\milestone_20260801_153926.log"
echo [milestone-detached] ASTRA_APPRENTICE_AUTOCOMPLETE=%ASTRA_APPRENTICE_AUTOCOMPLETE% >> "C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra\runs\milestone_20260801_153926.log"
"C:\Astra\ASTRA_virgin_start_FINAL\astra_virgin\.venv\Scripts\python.exe" -u app.py >> "C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra\runs\milestone_20260801_153926.log" 2>&1
echo [milestone-detached] exit=%ERRORLEVEL% %DATE% %TIME% >> "C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra\runs\milestone_20260801_153926.log"
