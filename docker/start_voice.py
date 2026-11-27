"""Download public model weights once into a persistent volume, then serve speech."""
import os
import runpy
from pathlib import Path
from huggingface_hub import snapshot_download

root = Path(os.environ.get('HABITLY_MODEL_DIR', '/data/models'))
for name in ('tiny.en', 'base.en'):
    destination = root / ('whisper-' + name)
    if not (destination / 'model.bin').is_file():
        snapshot_download('Systran/faster-whisper-' + name, local_dir=str(destination))
runpy.run_path('/app/voice_server.py', run_name='__main__')
