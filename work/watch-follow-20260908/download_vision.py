from pathlib import Path
from huggingface_hub import snapshot_download
root = Path(__file__).resolve().parents[2]
snapshot_download('Qwen/Qwen3-VL-2B-Instruct', local_dir=root/'models/qwen3-vl-2b-instruct',
    allow_patterns=['*.json','*.safetensors','*.jinja','*.txt'], max_workers=4)
