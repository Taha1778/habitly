"""Loopback-only, memory-only speech transcription for Habitly."""
from runtime_config import load_env
load_env()
import os
import io
import json
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel
from faster_whisper.audio import decode_audio

def load_model(name, threads):
    return WhisperModel(str(Path(os.environ.get('HABITLY_MODEL_DIR', str(Path(__file__).resolve().parent / 'models'))) / ('whisper-' + name)),
                        device='cpu', compute_type='int8', cpu_threads=threads,
                        num_workers=1, local_files_only=True)


MODELS = {'live': load_model('tiny.en', 2), 'final': load_model('base.en', 4)}
# A final pass can start immediately while an abandoned live pass finishes.
BUSY = {mode: threading.Lock() for mode in MODELS}
MAX_BYTES = 12 * 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        self.reply(200 if self.path == '/health' else 404, {'ready': True})

    def do_POST(self):
        if self.path != '/transcribe':
            return self.reply(404, {'error': 'Not found.'})
        mode = 'live' if self.headers.get('X-Voice-Mode') == 'live' else 'final'
        lock = BUSY[mode]
        if not lock.acquire(blocking=False):
            return self.reply(429, {'error': 'Voice transcription is busy. Try again shortly.'})
        try:
            self.connection.settimeout(15)
            size = int(self.headers.get('Content-Length', '0'))
            if not 44 < size <= MAX_BYTES or self.headers.get('Transfer-Encoding'):
                return self.reply(413, {'error': 'Record a clip of up to 60 seconds.'})
            data = self.rfile.read(size)
            with wave.open(io.BytesIO(data)) as clip:
                rate, frames = clip.getframerate(), clip.getnframes()
                pcm = clip.readframes(frames) if frames <= rate * 61 else b''
                if (clip.getnchannels() != 1 or clip.getsampwidth() != 2
                        or not 8000 <= rate <= 96000 or not 0 < frames <= rate * 61
                        or len(pcm) != frames * 2):
                    raise ValueError('Invalid recording.')
            started = time.monotonic()
            audio = (np.frombuffer(pcm, dtype='<i2').astype(np.float32) / 32768
                     if rate == 16000 else decode_audio(io.BytesIO(data)))
            if not len(audio) or float(np.sqrt(np.mean(audio ** 2))) < .001:
                return self.reply(200, {'text': '', 'language': None, 'transcription_ms': 0, 'audio_seconds': frames / rate})
            segments, info = MODELS[mode].transcribe(audio, language='en', beam_size=1, temperature=0,
                condition_on_previous_text=False, vad_filter=True,
                vad_parameters={'min_silence_duration_ms': 350})
            text = ' '.join(segment.text.strip() for segment in segments).strip()
            self.reply(200, {'text': text, 'language': info.language,
                'transcription_ms': round((time.monotonic() - started) * 1000),
                'audio_seconds': round(frames / rate, 2)})
        except (ValueError, wave.Error, EOFError):
            self.reply(400, {'error': 'The recording could not be read. Tap the microphone to record again.'})
        except Exception:
            self.reply(503, {'error': 'Transcription could not finish. Retry this recording.'})
        finally:
            lock.release()


if __name__ == '__main__':
    ThreadingHTTPServer((os.environ.get('HABITLY_VOICE_HOST', '127.0.0.1'), int(os.environ.get('HABITLY_VOICE_PORT', '18966'))), Handler).serve_forever()
