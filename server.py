"""The one page of every session: a tab each, pushed to the browser as they change."""
import glob
import hashlib
import json
import os
import queue
import re
import sys
import signal
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from draw import Drawer, stop_all
from follow import Follow
from languages import ALL, NAMES
from store import HERE, SESSIONS, SETTINGS, Session, change_settings, mtime, read, settings, write_json

TICK = .2
CODE = hashlib.sha256(b''.join(open(os.path.join(HERE, f), 'rb').read() for f in ('server.py', 'store.py', 'follow.py', 'draw.py', 'languages.py', 'page.html'))).hexdigest()[:12]


def transcript(id):
    given = read(Session(id).path('transcript'))
    if given:   # a new session has no transcript yet: it will be there
        return given
    found = glob.glob(os.path.expanduser(f'~/.claude/projects/*/{id}.jsonl'))
    return found[0] if found else None


class Hub(threading.Thread):
    """Follows every open session and tells the browsers what changed."""

    def __init__(self):
        super().__init__(daemon=True)
        self.tabs, self.viewers, self.lock = {}, set(), threading.Lock()
        self.looked, self.settings_at = False, 0
        self.message = self.compose()

    def compose(self, focus=None):
        tabs = sorted(self.tabs.values(), key=lambda t: t['joined'])
        return dict(code=CODE, focus=focus, settings=settings(), tabs=[t['info'] for t in tabs])

    def scan(self):
        """One look at every session. Returns (changed, session to turn to)."""
        changed, focus = mtime(SETTINGS) != self.settings_at, None
        self.settings_at = mtime(SETTINGS)
        open_ids = {os.path.basename(os.path.dirname(p)) for p in glob.glob(os.path.join(SESSIONS, '*', 'open'))}
        for id in set(self.tabs) - open_ids:
            del self.tabs[id]
            changed = True
        for id in open_ids:
            tab = self.tabs.get(id)
            if tab is None:
                path = transcript(id)
                if not path:
                    continue
                s = Session(id)
                tab = self.tabs[id] = dict(session=s, follow=Follow(s, path), drawer=Drawer(s), joined=mtime(s.path('open')), seen=None, rev=0,
                                          # a session found on the first look was there before this server
                                          focus=0 if self.looked else mtime(s.path('focus')))
            s, f, d = tab['session'], tab['follow'], tab['drawer']
            try:
                f.poll()
                now = (f.pos, mtime(s.path('changed')), (d.busy, d.again), d.problem, f.busy(), self.settings_at)
                if now != tab['seen']:
                    d.look()
                    tab['seen'] = (*now[:2], (d.busy, d.again), d.problem, *now[4:])
                    turns = s.turns()
                    info = dict(id=id, title=f.title or f.prompt[:60], project=f.project, prompt=f.prompt[:400], working=f.busy(),
                                drawing=d.busy, again=d.again, problem=d.problem, translated=s.translated(), settings=self.settings_at, latest=turns[-1] if turns else None,
                                asks=not f.busy() and s.asks(), drawn=mtime(s.path('changed')))
                    if info != {k: v for k, v in tab.get('info', {}).items() if k != 'rev'}:
                        tab['rev'] += 1
                        tab['info'] = dict(info, rev=tab['rev'])
                        changed = True
                at = mtime(s.path('focus'))
                if at > tab['focus']:
                    tab['focus'], focus, changed = at, id, True
            except (OSError, ValueError, KeyError, TypeError) as e:
                print(f'{id}: {type(e).__name__}: {e}', file=sys.stderr, flush=True)
                tab.setdefault('info', dict(id=id, title='', project='', prompt='', working=False, drawing=False, again=False, problem=None,
                                            translated=False, latest=None, asks=False, drawn=0, rev=0))
        return changed, focus

    def run(self):
        while True:
            changed, focus = self.scan()
            self.looked = True
            if changed:
                with self.lock:
                    self.message = self.compose()
                    push = dict(self.message, focus=focus)
                    for q in self.viewers:
                        q.put(push)
            time.sleep(TICK)

    def watch(self):
        q = queue.Queue()
        with self.lock:
            q.put(self.message)
            self.viewers.add(q)
        return q

    def leave(self, q):
        with self.lock:
            self.viewers.discard(q)


def serve(port, url):
    os.makedirs(SESSIONS, exist_ok=True)
    os.chmod(SESSIONS, 0o700)   # answers of every project: nobody else's business
    hub = Hub()
    hosts = {f'127.0.0.1:{port}', f'localhost:{port}', url.split('://')[1].rstrip('/')}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *a):
            pass

        def allowed(self):
            """This machine only. A proxy may listen on every interface; it says who asked in X-Forwarded-For."""
            sources = [x.strip() for x in self.headers.get('X-Forwarded-For', '').split(',') if x.strip()]
            return self.headers.get('Host') in hosts and all(x in ('127.0.0.1', '::1') for x in sources)

        def reply(self, code, body, kind='application/json'):
            data = (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode()
            self.send_response(code)
            for k, v in (('Content-Type', kind + '; charset=utf-8'), ('Content-Length', str(len(data))),
                         ('Cache-Control', 'no-store'), ('X-Frame-Options', 'DENY')):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def session(self, id):
            tab = hub.tabs.get(id)
            return tab and tab['session']

        def do_GET(self):
            if not self.allowed():
                return self.reply(403, {})
            if self.path == '/':
                return self.reply(200, read(os.path.join(HERE, 'page.html')), 'text/html')
            if self.path == '/health':
                return self.reply(200, dict(ok=True, code=CODE, viewers=len(hub.viewers), tabs=list(hub.tabs)))
            if self.path == '/languages':
                return self.reply(200, ALL)
            if self.path == '/events':
                return self.events()
            m = re.fullmatch(r'/s/([\w-]+)/turns(?:/(\d+))?', self.path)
            s = m and self.session(m[1])
            if s and not m[2]:
                return self.reply(200, s.view_turns())
            if s and int(m[2]) in s.turns():
                return self.reply(200, s.view_turn(int(m[2])))
            self.reply(404, {})

        def events(self):
            self.send_response(200)
            for k, v in (('Content-Type', 'text/event-stream'), ('Cache-Control', 'no-store'), ('Connection', 'close')):
                self.send_header(k, v)
            self.end_headers()
            self.close_connection = True
            q = hub.watch()
            try:
                while True:
                    try:
                        data = 'data: ' + json.dumps(q.get(timeout=10), ensure_ascii=False) + '\n\n'
                    except queue.Empty:
                        data = ': still here\n\n'
                    self.wfile.write(data.encode())
                    self.wfile.flush()
            except OSError:
                pass
            finally:
                hub.leave(q)

        def do_POST(self):
            size = int(self.headers.get('Content-Length') or 0)
            body = self.rfile.read(min(size, 1000))
            m = re.fullmatch(r'/s/([\w-]+)/(view|close|retry)', self.path)
            if not self.allowed() or self.headers.get('Origin') not in {'http://' + h for h in hosts} or size > 1000:
                return self.reply(403, {})
            s = m and self.session(m[1])
            if not s and self.path != '/settings':
                return self.reply(404, {})
            if s and m[2] == 'close':
                s.drop('open')
                return self.reply(200, {})
            if s and m[2] == 'retry':
                hub.tabs[s.id]['drawer'].retry()
                return self.reply(200, {})
            try:
                asked = json.loads(body)
                if not s:
                    language, auto = asked['language'], asked['auto']
                    ok = language in NAMES and isinstance(auto, bool)
                else:
                    translated, turn = asked.get('translated'), asked.get('turn')
                    ok = translated in (None, True, False)
            except (ValueError, KeyError, TypeError, AttributeError):
                ok = False
            if not ok:
                return self.reply(400, {})
            if s:
                s.set_view(translated, turn)
            else:
                change_settings(language, auto)
            self.reply(200, {})

    class Server(ThreadingHTTPServer):
        allow_reuse_address = True
        daemon_threads = True

    server = Server(('127.0.0.1', port), Handler)
    write_json(os.path.join(SESSIONS, 'server.json'), dict(url=url, port=port, start=os.environ.get('SCREEN_START')))
    hub.start()
    print(f'{url} (127.0.0.1:{port})', flush=True)
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, stop_all)
    server.serve_forever()
