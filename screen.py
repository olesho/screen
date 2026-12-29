#!/usr/bin/env python3
"""Screen: Claude Code sessions' answers as drawn screens, a tab each on one page.
  serve                    the page's server (port $PORT, address $SCREEN_URL); runs all the time
  join                     give a session its tab and become its drawer: prints the page and a drawer number;
                           starts the server if it is not running
  close                    take the tab away and end the drawer; the drawings are kept
  status                   is the session on the page, is anyone drawing
  wait [--timeout 150]     print the next answer to draw, as JSON
  check N LANG             check turn N's scene and question in LANG, write its shot
  show N LANG              put turn N on the page (refused while check finds errors)
All but serve take --session ID (default $CLAUDE_CODE_SESSION_ID)."""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
import webbrowser

import store
from store import LANGS, Session, mtime, read_json, write_json

IDLE = 12 * 3600   # each wait costs the drawer a turn, so it gives up in the end


def health():
    where = read_json(os.path.join(store.SESSIONS, 'server.json'), {})
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{where['port']}/health", timeout=2) as r:
            return dict(json.load(r), url=where['url'])
    except (OSError, KeyError, ValueError):
        return None


def start_server():
    """Runs what $SCREEN_START said when the server last ran (a process manager), else a server of its own."""
    for _ in range(10):   # it may be restarting
        if health():
            return
        time.sleep(.2)
    where = read_json(os.path.join(store.SESSIONS, 'server.json'), {})
    if where.get('start'):
        subprocess.run(where['start'], shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
    else:
        os.makedirs(store.SESSIONS, exist_ok=True)
        args = [sys.executable, os.path.join(store.HERE, 'screen.py'), 'serve']
        if where:
            args += ['--port', str(where['port']), '--url', where['url']]
        with open(os.path.join(store.SESSIONS, 'server.log'), 'w') as log:
            subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    for _ in range(50):
        if health():
            return
        time.sleep(.2)
    sys.exit("the screen's server did not start" + ('' if where.get('start') else ': see sessions/server.log'))


def join(s, o):
    from server import transcript
    if not transcript(s.id):
        sys.exit(f'no transcript of session {s.id}')
    start_server()
    os.makedirs(s.path('turns'), exist_ok=True)
    write_json(s.path('drawer.json'), s.drawer() + 1)
    for n in s.turns():   # drafts of a drawer that was cut off
        for lang in LANGS:
            if not s.shown(n, lang):
                for name in ('scene.%s.html', 'question.%s.json', 'checks.%s.json', 'height.%s.json'):
                    if os.path.exists(s.turn_path(n, name % lang)):
                        os.remove(s.turn_path(n, name % lang))
    if not s.has('open'):
        s.touch('open')
    for name in ('alive', 'changed', 'focus'):
        s.touch(name)
    for _ in range(100):
        up = health()
        if up and s.id in up['tabs']:
            break
        time.sleep(.1)
    else:
        sys.exit('the server did not take the session')
    if not up['viewers'] and not o.no_open:
        webbrowser.open(up['url'] + '#' + s.id)
    print(json.dumps(dict(page=up['url'], drawer=s.drawer(), guide=os.path.join(store.HERE, 'GUIDE.md'))))


def todo(s, who=''):
    """The next drawing to make: the latest answer, else an earlier one asked for in another language."""
    turns = s.turns()
    if not turns:
        return None
    n = turns[-1]
    if os.path.exists(s.turn_path(n, 'skipped')):
        os.remove(s.turn_path(n, 'skipped'))
    if not s.ready(n):
        for k in turns[:-1]:
            if not s.ready(k):
                open(s.turn_path(k, 'skipped'), 'w').close()
    asked = s.view().get('turn')
    for n in [n] + ([asked] if asked in turns else []):
        lang, ready = s.want(n), s.ready(n)
        if lang not in ready and not s.as_text(n) and not os.path.exists(s.turn_path(n, 'skipped')):
            break
    else:
        return None
    a = s.answer(n)
    files = lambda l: dict(scene=s.turn_path(n, f'scene.{l}.html'), question=s.turn_path(n, f'question.{l}.json'))
    old = max(ready, key=lambda k: ready[k]['at'], default=None)
    earlier = [k for k in turns if k < n and s.ready(k)]
    write_json(s.turn_path(n, f'started.{lang}.json'), time.time())
    command = lambda c: f'python3 screen.py {c} {n} {lang} --session {s.id}{who}'
    return dict(turn=n, language=LANGS[lang], write=files(lang), shot=s.turn_path(n, f'shot.{lang}.png'),
                check=command('check'), show=command('show'), translate_from=files(old) if old else None,
                user_prompt=a['prompt'][:1500], parts=[dict(u=i, kind=k, text=t) for i, (k, t) in enumerate(a['units'])],
                agent_question=a['ask'],
                previous_scene=s.turn_path(earlier[-1], f'scene.{next(iter(s.ready(earlier[-1])))}.html') if earlier and not old else None)


def replaced(s, o):
    return o.drawer is not None and o.drawer != s.drawer()


def wait(s, o):
    end = time.time() + o.timeout
    while True:
        if replaced(s, o):
            return print('{"stop": "another drawer took over"}')
        if not s.has('open'):
            s.drop('alive')
            return print('{"stop": "the screen was closed"}')
        s.touch('alive')
        job = todo(s, '' if o.drawer is None else f' --drawer {o.drawer}')
        if job:
            return print(json.dumps(job, ensure_ascii=False, indent=1))
        if time.time() > end:
            break
        time.sleep(.5)
    turns = s.turns()
    since = max(s.answer(turns[-1])['captured'] if turns else 0, mtime(s.path('drawer.json')))
    if time.time() - since > IDLE:
        s.drop('alive')
        return print('{"stop": "no new answer for 12 hours"}')
    print('{"nothing_yet": "run wait again"}')


def check_or_show(s, o):
    from check import check
    if replaced(s, o):
        sys.exit('STOP: another drawer took over; end now')
    s.touch('alive')
    errors, notes = check(s, o.n, o.lang)
    for x in errors:
        print('ERROR', x)
    for x in notes:
        print('NOTE', x)
    if errors:
        sys.exit(1)
    if o.command == 'check':
        return print('ok; look at', s.turn_path(o.n, f'shot.{o.lang}.png'))
    now = time.time()
    write_json(s.turn_path(o.n, f'shown.{o.lang}.json'),
               dict(at=now, seconds=round(now - read_json(s.turn_path(o.n, f'started.{o.lang}.json'), now))))
    s.touch('changed')
    print('on screen')


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='command', required=True, metavar='COMMAND')
    serve = sub.add_parser('serve')
    serve.add_argument('--port', type=int, default=int(os.environ.get('PORT') or 7650))
    serve.add_argument('--url', default=os.environ.get('SCREEN_URL'))
    c = {name: sub.add_parser(name) for name in ('join', 'close', 'status', 'wait', 'check', 'show')}
    for x in c.values():
        x.add_argument('--session', default=os.environ.get('CLAUDE_CODE_SESSION_ID'))
    c['join'].add_argument('--no-open', action='store_true')
    c['wait'].add_argument('--timeout', type=float, default=150)
    for name in ('check', 'show'):
        c[name].add_argument('n', type=int)
        c[name].add_argument('lang', choices=LANGS, metavar='LANG')
    for name in ('wait', 'check', 'show'):
        c[name].add_argument('--drawer', type=int)
    o = p.parse_args()
    if o.command == 'serve':
        from server import serve
        return serve(o.port, (o.url or f'http://127.0.0.1:{o.port}').rstrip('/') + '/')
    try:
        s = Session(o.session)
    except ValueError as e:
        sys.exit(str(e))
    if o.command == 'join':
        join(s, o)
    elif o.command == 'close':
        s.drop('open')
        print('closed')
    elif o.command == 'status':
        up = health()
        print(json.dumps(dict(server=bool(up), page=up['url'] if up and s.id in up['tabs'] else None, drawer=s.drawing())))
    elif o.command == 'wait':
        wait(s, o)
    else:
        check_or_show(s, o)


if __name__ == '__main__':
    main()
