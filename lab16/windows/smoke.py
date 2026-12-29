"""Check actual Windows process and navigation against a disposable loopback fixture."""
import ctypes
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import threading
import time

user32 = ctypes.windll.user32
user32.FindWindowW.restype = ctypes.c_void_p
user32.FindWindowW.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p)

def launch(title):
    proc = subprocess.Popen([str(Path('release/FlyGram.exe').resolve())])
    try:
        for _ in range(180):
            if proc.poll() is not None:
                raise RuntimeError(f'FlyGram quit with {proc.returncode}')
            if user32.FindWindowW(None, 'FlyGram Desktop · ' + title):
                print('OK:', title)
                return
            time.sleep(.25)
        raise RuntimeError(f'Missing window: {title}')
    finally:
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(proc.pid)], capture_output=True)
        proc.wait(timeout=10)

class Fixture(BaseHTTPRequestHandler):
    name = 'Other'
    def do_GET(self):
        if self.path == '/owpengram/server-info':
            body = json.dumps(dict(name=self.name, dc_id=2)).encode()
        elif self.path == '/':
            body = b'<title>FlyGram Web</title><h1>FlyGram</h1>'
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type', 'text/html' if self.path == '/' else 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

if __name__ == '__main__':
    launch('Сервер недоступен')
    with ThreadingHTTPServer(('127.0.0.1', 18086), Fixture) as http:
        threading.Thread(target=http.serve_forever, daemon=True).start()
        launch('На этом порту другой сервер')
        Fixture.name = 'FlyGram'
        launch('FlyGram')
        http.shutdown()
