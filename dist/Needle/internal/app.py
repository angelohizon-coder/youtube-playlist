"""Needle's loopback-only Windows application server."""
import argparse
import csv
import json
import os
import secrets
import sqlite3
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import conversion
import discovery
import enrichment
import google_api
import organizer
import public_playlist
import releases
import studio
import youtube_search
from library import Library

WEB = Path(__file__).resolve().parent / 'web'
TYPES = {'.html': 'text/html; charset=utf-8', '.css': 'text/css', '.js': 'text/javascript',
         '.svg': 'image/svg+xml', '.ico': 'image/x-icon', '.woff2': 'font/woff2'}


def choose_folder():
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes('-topmost', True)
    try:
        return filedialog.askdirectory(parent=root, title="Choose your music folder", mustexist=True)
    finally:
        root.destroy()


class AppServer(ThreadingHTTPServer):
    def __init__(self, home):
        self.lib = Library(home)
        self.studio = studio.Studio(self.lib)
        self.organizer = organizer.Organizer()
        self.secret = secrets.token_urlsafe(32)
        self.last_use = time.monotonic()
        self.busy = threading.Lock()
        self.stopping = False
        super().__init__(('127.0.0.1', 0), Handler)
        self.host = '127.0.0.1:' + str(self.server_port)
        self.origin = "http://" + self.host

    def run(self, action, body):
        if action == 'ping':
            return {}
        if action == 'quit':
            self.stopping = True
            return {}
        if action == 'state':
            return self.lib.info()
        if action == 'theme':
            self.lib.set('dark', body.get('dark') is True)
            return {}
        if action == 'folder':
            folder = choose_folder()
            if folder:
                self.studio.grant(folder)
            return {'folder': folder}
        if action == 'refresh' or action.startswith('studio'):
            if action in ('studioOpen', 'studioChoose', 'studioBatchSave', 'refresh'):
                if type(body.get('id')) is not int or not 0 < body['id'] < 2**63:
                    raise ValueError('Open an existing scan first.')
            if action == 'refresh':
                return self.lib.refresh(body['id'], body.get('signature'))
            return self.studio.run(action, body)
        if action == 'youtubeSearch':
            track = organizer.track_info(body.get('track'))
            account = self.lib.token if body.get('account') is True else None
            track['artistAliases'] = discovery.artist_aliases(body.get('aliases', []))
            return youtube_search.find(track, body.get('query', ''), account,
                                       auto_fallback=body.get('autoFallback') is True)
        if action == 'linkInfo':
            return youtube_search.link_metadata(body.get('url'), lookup=body.get('lookup') is True)
        if action == 'saveLink':
            return self.organizer.save_link(body)
        if action == 'audioInfo':
            info = self.organizer.info(organizer.track_info(body.get('track')))
            return dict(info, connected=bool(self.lib.setting('auth')))
        if action == 'organize':
            position = None
            if 'report' in body:
                report_id = body['report']
                if type(report_id) is not int or not 0 < report_id < 2**63:
                    raise ValueError('Choose an existing scan.')
                report = self.lib.report(report_id)
                position = next((i for i, row in enumerate(report["rows"]) if row["key"] == body.get("row")), None)
                if position is None:
                    raise ValueError('The track has changed. Reopen the report.')
                body = {k: v for k, v in body.items() if k not in ('row', 'report')}
            saved = self.organizer.save(body)
            if position is not None and saved.get('path'):
                try:
                    self.lib.record_copy(report_id, position, saved['path'])
                except (OSError, sqlite3.Error):
                    saved['warning'] = 'Saved the copy. Rescan the destination to update this report.'
            return saved
        if action == 'convert':
            if set(body) != {'format'} or body['format'] not in ('mp3', 'flac'):
                raise ValueError("Choose MP3 or FLAC and select your file in Windows.")
            return conversion.convert(body['format'])
        if action == 'connect':
            result = self.lib.connect(body['config'], body['drive'] is True, downloads=body.get('downloads') is True)
            self.organizer = organizer.Organizer()
            self.studio = studio.Studio(self.lib)
            enrichment.clear_cache()
            return result
        if action == 'clear':
            self.organizer = organizer.Organizer()
            result = self.lib.clear(body.get('disconnect') is True)
            self.studio = studio.Studio(self.lib)
            enrichment.clear_cache()
            return result
        if action == 'playlists':
            return google_api.playlists(self.lib.token())
        if action == 'scan':
            return self.lib.scan(body, body.get('demo') is True)
        if action == 'report':
            if not isinstance(body.get('id'), int) or not 0 < body['id'] < 2**63:
                raise ValueError('Choose an existing scan.')
            return self.lib.report(body['id'], body.get('decision'))
        if action == 'lookup':
            return releases.lookup(body['query'], body['quality'])
        if action == 'discover':
            return discovery.discover(body)
        if action == 'tracklist':
            return discovery.tracklist(body)
        if action == 'remember':
            return self.lib.remember(body)
        raise ValueError("Unknown action.")


class Handler(BaseHTTPRequestHandler):
    server: AppServer

    def setup(self):
        self.request.settimeout(15)
        super().setup()

    def log_message(self, *args):
        pass

    def respond(self, status, data, mime='application/json'):
        if mime == 'application/json':
            data = json.dumps(data, separators=(',', ':')).encode()
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy',
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob:; media-src 'self' blob:; object-src 'none'; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'; connect-src 'self'")
        self.end_headers()
        try:
            self.wfile.write(data)
        except OSError:
            pass

    def do_GET(self):
        if self.headers.get("Host") != self.server.host:
            return self.respond(403, {})
        resource = self.path.split('?', 1)[0].lstrip('/') or "index.html"
        try:
            path = (WEB / resource).resolve()
            if path.is_relative_to(WEB) and path.suffix in TYPES and path.is_file():
                return self.respond(200, path.read_bytes(), TYPES[path.suffix])
        except (OSError, ValueError):
            pass
        self.respond(404, {})

    def do_POST(self):
        app = self.server
        if (self.headers.get('Host') != app.host or self.headers.get('Origin') != app.origin
                or self.headers.get_content_type() != 'application/json'
                or not secrets.compare_digest(self.headers.get('X-Needle', '').encode(), app.secret.encode())
                or not self.path.startswith('/api/')):
            return self.respond(403, {'error': 'Reopen Needle from the Windows launcher.'})
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 4*1024*1024:
                raise ValueError("Choose a smaller list. The request limit is 4 MB.")
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError("Expected a JSON request.")
            action = self.path[5:]
            app.last_use = time.monotonic()
            if action == 'ping':
                return self.respond(200, {})
            # Discovery has its own per-source concurrency limits and never
            # touches the library. A slow provider must not lock local scans.
            if action in ('discover', 'tracklist', 'studioConfig', 'linkInfo') or (action == 'youtubeSearch' and body.get('account') is not True):
                return self.respond(200, app.run(action, body))
            if not app.busy.acquire(blocking=False):
                return self.respond(409, {'error': 'Another task is running. Try again when it finishes.'})
            try:
                result = app.run(action, body)
            finally:
                app.last_use = time.monotonic()
                app.busy.release()
            if action in ('studioPlay', 'studioCover'):
                return self.respond(200, *result)
            self.respond(200, result)
        except public_playlist.PlaylistError as exc:
            self.respond(400, dict(error=str(exc), playlistError=True, playlistId=exc.playlist_id))
        except (ValueError, csv.Error) as exc:
            self.respond(400, {'error': str(exc)})
        except (OSError, sqlite3.Error):
            self.respond(500, {'error': 'Could not access the selected folder or local database. Check permissions and retry.'})
        except Exception:
            self.respond(500, {'error': 'This request could not finish. Check your inputs and reopen Needle if it persists.'})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--test-port-file', type=Path)
    test = parser.parse_args().test_port_file
    home = test.parent / 'test-library' if test else Path(os.environ['LOCALAPPDATA']) / 'Needle'
    if not (WEB/'index.html').exists():
        raise RuntimeError("Dashboard is missing. Rebuild or extract the entire application folder.")
    with AppServer(home) as server:
        url = server.origin + '/#' + server.secret
        if test:
            with test.open('x', encoding='utf-8') as f:
                f.write(url)
        elif not webbrowser.open(url):
            raise RuntimeError("Choose a Windows default browser and launch Needle again.")
        server.timeout = 1
        while not server.stopping and (server.busy.locked() or time.monotonic() - server.last_use < 180):
            server.handle_request()


if __name__ == '__main__':
    main()
