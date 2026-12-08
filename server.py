#!/usr/bin/env python3
"""Сервери плейлист: бе корбар, бе токен, бе лимити дастгоҳ.

    python3 server.py              # порт 8080
    PORT=9000 python3 server.py

Линк барои барномаи IPTV:  http://<IP-и-сервер>:8080/playlist.m3u
Плейлист ҳар 24 соат худкор нав мешавад.
"""
import os, subprocess, sys, threading, time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(HERE, "public", "playlist.m3u")
PORT = int(os.environ.get("PORT", 8080))
EVERY = int(os.environ.get("UPDATE_HOURS", 24)) * 3600


def updater():
    while True:
        try:
            subprocess.run([sys.executable, os.path.join(HERE, "build.py"), "-o", FILE], check=True)
        except Exception as e:
            print("Навсозӣ нашуд:", e, file=sys.stderr)
        time.sleep(EVERY)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.split("?")[0] in ("/", "/playlist.m3u", "/playlist.m3u8"):
            if not os.path.exists(FILE):
                self.send_error(503, "Playlist is being built, try again in a few minutes")
                return
            data = open(FILE, "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", "audio/x-mpegurl; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(data)
        else:
            self.send_error(404)

    do_HEAD = do_GET


if __name__ == "__main__":
    threading.Thread(target=updater, daemon=True).start()
    print(f"Сервер: http://0.0.0.0:{PORT}/playlist.m3u")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
