#!/usr/bin/env python3
"""Habitly frontend and gateway to its loopback data service."""
import http.client
import hashlib
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, unquote
from runtime_config import load_env, timezone_name
load_env()
import notification_store
import chat_media
import chat_engine
import inbody_store

ROOT = Path(__file__).resolve().parent / 'public'
MAX_BODY = 12 * 1024 * 1024
BACKEND = urlsplit(os.environ.get('HABITLY_BACKEND_URL', 'http://127.0.0.1:8765'))
VOICE = urlsplit(os.environ.get('HABITLY_VOICE_URL', 'http://127.0.0.1:18966'))
PUBLIC = {
    '/notifications.js': ('notifications.js', 'text/javascript; charset=utf-8'),
    '/notifications.css': ('notifications.css', 'text/css; charset=utf-8'),
    '/fonts/dm-sans.ttf': ('fonts/dm-sans.ttf', 'font/ttf'),
    '/manifest.webmanifest': ('manifest.webmanifest', 'application/manifest+json'),
    '/icon.svg': ('icon.svg', 'image/svg+xml'),
    '/icon-192.png': ('icon-192.png', 'image/png'),
    '/icon-512.png': ('icon-512.png', 'image/png'),
    '/offline.html': ('offline.html', 'text/html; charset=utf-8'),
    '/sw.js': ('sw.js', 'text/javascript; charset=utf-8'),
    '/chat.js': ('chat.js', 'text/javascript; charset=utf-8'),
    '/chat.css': ('chat.css', 'text/css; charset=utf-8'),
    '/hot-reload.js': ('hot-reload.js', 'text/javascript; charset=utf-8'),
    '/voice.js': ('voice.js', 'text/javascript; charset=utf-8'),
    '/voice-worklet.js': ('voice-worklet.js', 'text/javascript; charset=utf-8'),
    '/inbody.js': ('inbody.js', 'text/javascript; charset=utf-8'),
    '/inbody.css': ('inbody.css', 'text/css; charset=utf-8'),
    '/glucose-reports.js': ('glucose-reports.js', 'text/javascript; charset=utf-8'),
    '/glucose-reports.css': ('glucose-reports.css', 'text/css; charset=utf-8'),
}
class Handler(BaseHTTPRequestHandler):
    server_version = 'Habitly'

    def log_message(self, *_):
        # No request paths or health data in access logs.
        pass

    def reply(self, status, body=b'', kind='text/html; charset=utf-8', headers=None):
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store, private')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'same-origin')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Strict-Transport-Security', 'max-age=31536000')
        self.send_header('Permissions-Policy', 'camera=(self), microphone=(self)')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; worker-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != 'HEAD':
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass  # A stopped dictation intentionally cancels its live request.

    def same_origin(self):
        origin = self.headers.get('Origin', '')
        return bool(origin) and urlsplit(origin).netloc.lower() == self.headers.get('Host', '').lower()

    def read_body(self):
        try:
            size = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            raise ValueError('Invalid request size')
        if size < 0 or size > MAX_BODY or self.headers.get('Transfer-Encoding'):
            raise ValueError('Request is too large')
        return self.rfile.read(size)

    def handle_request(self):
        path = urlsplit(self.path).path
        if path == '/runtime-config.js' and self.command in ('GET', 'HEAD'):
            return self.reply(200, ('window.HABITLY_CONFIG='+json.dumps({'timezone':timezone_name()})+';').encode(), 'text/javascript; charset=utf-8')
        if path in PUBLIC and self.command in ('GET', 'HEAD'):
            name, kind = PUBLIC[path]
            if not (ROOT / name).is_file():
                return self.reply(404, b'Not found', 'text/plain')
            return self.reply(200, (ROOT / name).read_bytes(), kind)
        if path in ('/login', '/logout'):
            return self.reply(303, headers={'Location': '/', 'Set-Cookie': '__Host-habitly=; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age=0'})
        if self.command not in ('GET', 'HEAD') and not self.same_origin():
            return self.reply(403, b'{"error":"Open Habitly directly to make changes."}', 'application/json')
        if path == '/api/notifications' or path.startswith('/api/notifications/'):
            try:
                if self.command == 'GET' and path.endswith('/config'):
                    result = notification_store.config()
                elif self.command == 'GET' and path == '/api/notifications':
                    result = notification_store.inbox(parse_qs(urlsplit(self.path).query).get('device_id',[''])[0])
                elif self.command == 'POST':
                    raw = self.read_body()
                    if len(raw)>12000: raise ValueError('Invalid notification request.')
                    data=json.loads(raw)
                    if not isinstance(data,dict): raise ValueError('Invalid notification request.')
                    action={'/api/notifications/device':notification_store.register,'/api/notifications/read':notification_store.mark_read,'/api/notifications/test':notification_store.test}.get(path)
                    if action is None: return self.reply(404)
                    result=action(data)
                else:
                    return self.reply(405)
                return self.reply(200,json.dumps(result).encode(),'application/json')
            except (ValueError,TypeError,AttributeError):
                return self.reply(400,b'{"error":"Check notification settings and try again."}','application/json')
            except Exception:
                return self.reply(503,b'{"error":"Notifications are temporarily unavailable."}','application/json')
        if path == '/api/app-version' and self.command in ('GET', 'HEAD'):
            files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()[:16]
                     for p in ROOT.iterdir() if p.suffix in ('.html', '.css', '.js')}
            return self.reply(200, json.dumps({'files': files, 'backend_generation': self.server.generation}).encode(), 'application/json')
        if path == '/api/inbody' or path.startswith('/api/inbody/'):
            try:
                parts = path.strip('/').split('/')
                status = 200
                if self.command == 'GET' and path == '/api/inbody':
                    result = inbody_store.listing()
                elif self.command in ('GET', 'HEAD') and len(parts) == 4 and parts[2] == 'reports':
                    file, kind = inbody_store.report(parts[3])
                    types = {'pdf': 'application/pdf', 'jpg': 'image/jpeg', 'png': 'image/png', 'webp': 'image/webp', 'heic': 'image/heic'}
                    return self.reply(200, file.read_bytes(), types[kind], {'Content-Disposition': 'inline; filename="InBody-report.' + kind + '"'})
                elif self.command == 'POST' and path == '/api/inbody/import':
                    result = inbody_store.upload(self.read_body(), unquote(self.headers.get('X-Report-Name', 'InBody report')))
                    status = 202
                elif self.command == 'POST' and len(parts) == 5 and parts[2] == 'imports' and parts[4] == 'retry':
                    inbody_store.retry(parts[3]); result = {'ok': True}
                elif self.command == 'DELETE' and len(parts) == 4 and parts[2] == 'imports':
                    inbody_store.discard(parts[3]); result = {'ok': True}
                elif self.command == 'POST' and path == '/api/inbody':
                    result = inbody_store.save(json.loads(self.read_body()))
                    status = 201
                elif self.command == 'PUT' and len(parts) == 3:
                    result = inbody_store.save(json.loads(self.read_body()), parts[2])
                elif self.command == 'DELETE' and len(parts) == 3:
                    result = inbody_store.delete(parts[2])
                else:
                    return self.reply(405)
                return self.reply(status, json.dumps(result).encode(), 'application/json')
            except (ValueError, TypeError, AttributeError, FileNotFoundError) as error:
                return self.reply(400, json.dumps({'error': str(error)[:350] or 'Check the assessment fields.'}).encode(), 'application/json')
            except Exception:
                return self.reply(503, b'{"error":"InBody records are temporarily unavailable. Please try again."}', 'application/json')
        if path == '/api/transcribe' and self.command == 'POST':
            try:
                body = self.read_body()
                if self.headers.get('Content-Type', '').split(';')[0] not in ('audio/wav', 'audio/x-wav'):
                    return self.reply(415, b'{"error":"Use a WAV voice recording."}', 'application/json')
            except ValueError:
                return self.reply(413, b'{"error":"Record a clip of up to 60 seconds."}', 'application/json')
            connection = http.client.HTTPConnection(VOICE.hostname, VOICE.port or 80, timeout=75)
            try:
                mode = 'live' if self.headers.get('X-Voice-Mode') == 'live' else 'final'
                connection.request('POST', '/transcribe', body=body,
                    headers={'Content-Type': 'audio/wav', 'X-Voice-Mode': mode})
                response = connection.getresponse()
                return self.reply(response.status, response.read(), 'application/json')
            except (OSError, http.client.HTTPException):
                return self.reply(503, b'{"error":"Voice transcription is unavailable. Retry your recording shortly."}', 'application/json')
            finally:
                connection.close()
        if path.startswith('/api/chat/photos/') and self.command in ('GET','HEAD'):
            try:
                photo=chat_engine.photo_path(path.removeprefix('/api/chat/photos/'))
                return self.reply(200,photo.read_bytes(),'image/jpeg')
            except (ValueError,FileNotFoundError):
                return self.reply(404,b'Photo not found.','text/plain')
        if path in ('/api/chat', '/api/chat/retry'):
            try:
                if self.command == 'GET' and path == '/api/chat':
                    conversation = parse_qs(urlsplit(self.path).query).get('conversation_id', [''])[0]
                    result = {'messages': chat_engine.history(conversation)}
                    status = 200
                elif self.command == 'POST':
                    raw = self.read_body()
                    photos=[]
                    if self.headers.get('Content-Type','').startswith('multipart/form-data') and path=='/api/chat':
                        data,photos=chat_media.parse(raw,self.headers['Content-Type'])
                    else:
                        if len(raw) > 30000: raise ValueError('Your message is too long.')
                        data = json.loads(raw)
                    if not isinstance(data, dict):
                        raise ValueError('Invalid chat request.')
                    if path.endswith('/retry'):
                        chat_engine.retry(data.get('conversation_id'), data.get('job_id'))
                        result = {'ok': True}
                    else:
                        result = {'id': chat_engine.submit(data.get('conversation_id'), data.get('client_id'), data.get('message'), photos=photos)}
                    status = 202
                else:
                    return self.reply(405)
                return self.reply(status, json.dumps(result).encode(), 'application/json')
            except (ValueError, TypeError, AttributeError) as error:
                detail=str(error) if isinstance(error,ValueError) else 'Check your message and try again.'
                return self.reply(400, json.dumps({'error': detail[:250]}).encode(), 'application/json')
            except Exception:
                return self.reply(503, b'{"error":"Chat is temporarily unavailable. Try again shortly."}', 'application/json')
        if path in ('/', '/index.html', '/meals', '/meals/') and self.command in ('GET', 'HEAD'):
            return self.reply(200, (ROOT / 'index.html').read_bytes())
        target = self.path.removeprefix('/meals') if self.path.startswith('/meals/') else self.path
        if not target.startswith(('/api/', '/photos/', '/vendor/')):
            return self.reply(404, b'Not found', 'text/plain')
        try:
            body = self.read_body() if self.command not in ('GET', 'HEAD') else None
        except ValueError:
            return self.reply(413, b'Request is too large', 'text/plain')
        meal_kind = None
        if target.split('?')[0].startswith('/api/meals') and self.command in ('POST','PUT') and body:
            try:
                if self.headers.get('Content-Type','').startswith('application/json'):
                    meal_kind=json.loads(body).get('meal_type')
                elif self.headers.get('Content-Type','').startswith('multipart/form-data'):
                    from email.parser import BytesParser
                    from email.policy import default
                    message=BytesParser(policy=default).parsebytes(('Content-Type: '+self.headers['Content-Type']+'\r\nMIME-Version: 1.0\r\n\r\n').encode()+body)
                    for part in message.iter_parts():
                        if part.get_param('name',header='content-disposition')=='meal_type':
                            meal_kind=part.get_payload(decode=True).decode('utf-8')
                if meal_kind is not None: notification_store.category(meal_kind)
            except (ValueError,TypeError,AttributeError,UnicodeError):
                return self.reply(400,b'{"error":"Choose a valid meal type."}','application/json')
        headers = {k: self.headers[k] for k in ('Host', 'Origin', 'Content-Type', 'Accept') if k in self.headers}
        conn = http.client.HTTPConnection(BACKEND.hostname, BACKEND.port or 80, timeout=45)
        try:
            conn.request(self.command, target, body=body, headers=headers)
            response = conn.getresponse()
            payload=response.read()
            if target.split('?')[0].startswith('/api/meals') and 200<=response.status<300:
                try:
                    result=json.loads(payload)
                    if self.command=='GET':
                        meals=result.get('meals',[]) if isinstance(result,dict) else result
                        kinds=notification_store.labels()
                        if isinstance(meals,list):
                            for meal in meals:
                                if isinstance(meal,dict): meal['meal_type']=kinds.get(str(meal.get('meal_id')),'auto')
                        payload=json.dumps(result).encode()
                    elif meal_kind is not None:
                        ident=result.get('meal_id') if isinstance(result,dict) else None
                        if not ident and self.command=='PUT': ident=target.split('?')[0].rstrip('/').split('/')[-1]
                        if ident: notification_store.label_meal(ident,meal_kind)
                except (ValueError,TypeError,AttributeError):
                    pass
            self.reply(response.status, payload, response.getheader('Content-Type', 'application/json'))
        except (OSError, http.client.HTTPException):
            self.reply(502, b'{"error":"The data service is temporarily unavailable. Try again shortly."}', 'application/json')
        finally:
            conn.close()

    do_GET = do_HEAD = do_POST = do_PUT = do_DELETE = handle_request


if __name__ == '__main__':
    ThreadingHTTPServer.allow_reuse_address = True
    port = int(os.environ.get('HABITLY_PORT', '18965'))
    host=os.environ.get('HABITLY_HOST','127.0.0.1')
    server = ThreadingHTTPServer((host, port), Handler)
    server.generation = time.time_ns()
    print(f'Habitly listening on http://127.0.0.1:{port}', flush=True)
    if os.environ.get('HABITLY_HOT_RELOAD', '1') == '1':
        def revisions():
            return {str(p): p.stat().st_mtime_ns for p in Path(__file__).parent.glob('*.py')}
        previous = revisions()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        while True:
            time.sleep(.75)
            if revisions() != previous:
                server.shutdown()
                server.server_close()
                os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve())])
    else:
        server.serve_forever()
