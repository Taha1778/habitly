"""Drain meal and workout queues without requiring systemd inside a container."""
import os
import subprocess
import sys
import time

while True:
    pending = subprocess.run([sys.executable, '/app/backend/has_pending.py'], check=False)
    if pending.returncode == 0:
        subprocess.run([sys.executable, '/app/backend/analyze_pending.py'], check=False)
    subprocess.run([sys.executable, '/app/backend/generate_workout.py'], check=False)
    time.sleep(max(1, int(os.environ.get('MEAL_POLL_SECONDS', '10'))))
