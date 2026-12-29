#!/usr/bin/env python3
"""Screen: Claude Code sessions' answers as drawn screens, a tab each on one page.
  serve                    the page's server (port $PORT, address $SCREEN_URL); runs all the time
  install, uninstall       the /screen command: link the skill, add the hook to Claude Code's settings
  hook                     what that hook runs: join or close, with nothing left for Claude to do
  join                     give a session its tab; starts the server if it is not running
  close                    take the tab away; the drawings are kept
  status                   is the session on the page
  check N LANG             check turn N's scene and question in LANG, write its shot
  show N LANG              put turn N on the page (refused while check finds errors)
All but serve, install, uninstall and hook take --session ID (default $CLAUDE_CODE_SESSION_ID)."""
import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
import urllib.request
import webbrowser

import store
from store import LANGS, Session, read_json, write_json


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


def join(s, open_page=True):
    """Gives the session its tab. Returns the page's address."""
    from server import transcript
    if not transcript(s.id):
        sys.exit(f'no transcript of session {s.id}')
    start_server()
    os.makedirs(s.path('turns'), exist_ok=True)
    if not s.has('open'):
        s.touch('open')
    for name in ('changed', 'focus'):
        s.touch(name)
    for _ in range(100):
        up = health()
        if up and s.id in up['tabs']:
            break
        time.sleep(.1)
    else:
        sys.exit('the server did not take the session')
    if not up['viewers'] and open_page:
        webbrowser.open(up['url'] + '#' + s.id)
    return up['url']


def hook():
    """Claude Code runs this when the person types /screen, before Claude sees it, and Claude never does."""
    given = json.load(sys.stdin)
    try:
        s = Session(given['session_id'])
        if (given.get('command_args') or '').strip().lower() in ('stop', 'close', 'off'):
            s.drop('open')
            said = 'stopped'
        else:
            os.makedirs(s.dir, exist_ok=True)
            with open(s.path('transcript'), 'w') as f:
                f.write(given['transcript_path'])
            said = join(s)
    except (SystemExit, Exception) as e:
        said = f'not started: {e}'
    print(json.dumps(dict(decision='block', reason=f'Screen: {said}', hookSpecificOutput=dict(
        hookEventName='UserPromptExpansion', suppressOriginalPrompt=True))))


def install(remove=False):
    """Links the skill and adds the hook to Claude Code's own settings, leaving everything else there as it is."""
    home = os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~/.claude')
    link, target = os.path.join(home, 'skills', 'screen'), os.path.join(store.HERE, 'skill')
    if os.path.islink(link) and (remove or os.path.realpath(link) != os.path.realpath(target)):
        os.remove(link)
    if not remove and not os.path.lexists(link):
        os.makedirs(os.path.dirname(link), exist_ok=True)
        os.symlink(target, link)
    path = os.path.realpath(os.path.join(home, 'settings.json'))
    before = store.read(path)
    settings = json.loads(before or '{}')
    entries = [e for e in settings.get('hooks', {}).get('UserPromptExpansion', [])
               if not any('screen.py' in h.get('command', '') and h['command'].endswith(' hook') for h in e.get('hooks', []))]
    if not remove:
        entries.append(dict(matcher='screen', hooks=[dict(
            type='command', command=f"python3 {shlex.quote(os.path.join(store.HERE, 'screen.py'))} hook", timeout=60)]))
    hooks = settings.setdefault('hooks', {})
    hooks['UserPromptExpansion'] = entries
    if not entries:
        del hooks['UserPromptExpansion']
    if not hooks:
        del settings['hooks']
    after = json.dumps(settings, ensure_ascii=False, indent=2) + '\n'
    if json.loads(before or '{}') != settings:
        if before is not None:
            shutil.copy2(path, path + '.before-screen')
        with open(path + '.tmp', 'w') as f:
            f.write(after)
        if before is not None:
            shutil.copymode(path, path + '.tmp')
        os.replace(path + '.tmp', path)
    print('removed' if remove else 'installed: type /screen in a Claude Code session')


def check_or_show(s, o):
    from check import check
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
    for name in ('install', 'uninstall', 'hook'):
        sub.add_parser(name)
    c = {name: sub.add_parser(name) for name in ('join', 'close', 'status', 'check', 'show', 'wait')}
    for x in c.values():
        x.add_argument('--session', default=os.environ.get('CLAUDE_CODE_SESSION_ID'))
    c['join'].add_argument('--no-open', action='store_true')
    c['wait'].add_argument('rest', nargs=argparse.REMAINDER)
    for name in ('check', 'show'):
        c[name].add_argument('n', type=int)
        c[name].add_argument('lang', choices=LANGS, metavar='LANG')
    o, _ = p.parse_known_args()
    if o.command == 'serve':
        from server import serve
        return serve(o.port, (o.url or f'http://127.0.0.1:{o.port}').rstrip('/') + '/')
    if o.command == 'wait':   # an older version's subagent, still asking for work
        return print('{"stop": "the server has the answers drawn now"}')
    if o.command == 'hook':
        return hook()
    if o.command in ('install', 'uninstall'):
        return install(remove=o.command == 'uninstall')
    try:
        s = Session(o.session)
    except ValueError as e:
        sys.exit(str(e))
    if o.command == 'join':
        print(json.dumps(dict(page=join(s, not o.no_open))))
    elif o.command == 'close':
        s.drop('open')
        print('closed')
    elif o.command == 'status':
        up = health()
        print(json.dumps(dict(server=bool(up), page=up['url'] if up and s.id in up['tabs'] else None)))
    else:
        check_or_show(s, o)


if __name__ == '__main__':
    main()
