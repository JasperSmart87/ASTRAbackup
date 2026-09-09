@echo off
setlocal
rem Direct local weights. The ordinary run_astra.bat remains the API fallback.
set "ASTRA_LLM_MODE=local"
set "HF_HUB_OFFLINE=1"
set "TRANSFORMERS_OFFLINE=1"
rem Tested local eyes. Keep both compact models resident to avoid reload delays.
if not defined ASTRA_VISION_MODEL_PATH if exist "%~dp0models\qwen3-vl-2b-instruct\model.safetensors" (
    set "ASTRA_VISION_MODEL_PATH=%~dp0models\qwen3-vl-2b-instruct"
    if not defined ASTRA_VISION_KEEP_WARM set "ASTRA_VISION_KEEP_WARM=1"
    if not defined ASTRA_VISION_EVICT_ARCHITECT set "ASTRA_VISION_EVICT_ARCHITECT=0"
)
call "%~dp0run_astra.bat"
exit /b %errorlevel%
