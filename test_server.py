"""python3 test_server.py: the server with two made-up sessions, over HTTP."""
import http.client
import json
import os
import queue
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

home = tempfile.mkdtemp()
project = home + '/.claude/projects/p'
os.makedirs(project)
with socket.socket() as x:
    x.bind(('127.0.0.1', 0))
    port = x.getsockname()[1]
os.environ['SCREEN_SESSIONS'] = home + '/sessions'
from store import write_json   # noqa: E402
env = {**{k: v for k, v in os.environ.items() if k != 'SCREEN_START'}, 'HOME': home, 'SCREEN_SESSIONS': home + '/sessions', 'PORT': str(port), 'SCREEN_URL': 'http://screen.test'}
count = 0


def say(id, kind, text, stop=None, **more):
    global count
    count += 1
    with open(f'{project}/{id}.jsonl', 'a') as f:
        f.write(json.dumps(dict(type=kind, uuid=f'{id}{count}', cwd='/w/' + id, message=dict(content=[dict(type='text', text=text)], stop_reason=stop), **more)) + '\n')


def run(*args):
    r = subprocess.run([sys.executable, 'screen.py', *args], env=env, capture_output=True, text=True)
    return r.returncode, r.stdout.strip() + r.stderr.strip()


def ask(method, path, body=None, **headers):
    c = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
    c.request(method, path, json.dumps(body) if body else None, {'Host': 'screen.test', **{k.replace('_', '-'): v for k, v in headers.items()}})
    r = c.getresponse()
    data = r.read()
    return r.status, json.loads(data) if data[:1] in (b'{', b'[') else data.decode()


def listen():
    q = queue.Queue()
    q.last = None
    c = http.client.HTTPConnection('127.0.0.1', port)
    c.request('GET', '/events', headers={'Host': 'screen.test'})
    r = c.getresponse()

    def read():
        for line in r:
            if line.startswith(b'data: '):
                q.put((time.time(), json.loads(line[6:])))
    threading.Thread(target=read, daemon=True).start()
    return q


def until(q, test, seconds=5):
    end = time.time() + seconds
    if q.last and test(q.last[1]):   # it is so already
        return q.last
    while True:
        try:
            at, m = q.last = q.get(timeout=max(.01, end - time.time()))
        except queue.Empty:
            raise AssertionError(f'did not happen; last: {q.last}') from None
        if test(m):
            return at, m


def start():
    p = subprocess.Popen([sys.executable, 'screen.py', 'serve'], env=env, stdout=subprocess.PIPE, text=True)
    p.stdout.readline()
    return p


# a stand-in for claude: writes the drawing its job asks for, or fails as told
fake = home + '/claude'
with open(fake, 'w') as f:
    f.write(f"#!{sys.executable}\nhome = {home!r}\n" + """
import json, os, subprocess, sys, time
said = sys.stdin.read()
job = json.loads(said[said.index('{'):])
with open(home + '/jobs', 'a') as f:
    f.write(json.dumps(dict(job, args=sys.argv[1:], cwd=os.getcwd())) + '\\n')
if os.path.exists(home + '/slow'):
    time.sleep(60)
if os.path.exists(home + '/stuck'):   # silent, but for notes that are no progress; the next try works
    os.remove(home + '/stuck')
    for _ in range(100):
        print(json.dumps(dict(type='system', subtype='api_retry')), flush=True)
        time.sleep(.5)
if os.path.exists(home + '/broken'):
    print(json.dumps(dict(type='result', is_error=True, result='You have hit your limit')))
    sys.exit(1)
text = job['parts'][0]['text']
open(job['write']['scene'], 'w').write('<h1 data-u=0>' + text + '</h1><small style="margin-top:40px">' + job['language'] + '</small>')
open(job['write']['question'], 'w').write(json.dumps(dict(ask='Go on?' if text == 'First answer.' else None, options=[])))
print(json.dumps(dict(type='assistant', message=dict(content=[dict(type='tool_use')]))), flush=True)
ok = subprocess.run(job['show'].split(), stdout=subprocess.DEVNULL).returncode == 0
print(json.dumps(dict(type='result', is_error=not ok, result='done')))
""")
os.chmod(fake, 0o755)
env['SCREEN_CLAUDE'] = fake
env['SCREEN_STALL'] = '4'


def jobs():
    return [json.loads(x) for x in open(home + '/jobs')] if os.path.exists(home + '/jobs') else []


def flag(name, on):
    open(f'{home}/{name}', 'w').close() if on else os.remove(f'{home}/{name}')


def type_screen(id, args=''):
    """What Claude Code's hook does when a person types /screen."""
    given = dict(session_id=id, transcript_path=f'{project}/{id}.jsonl', command_name='screen', command_args=args)
    r = subprocess.run([sys.executable, 'screen.py', 'hook'], env=env, input=json.dumps(given), capture_output=True, text=True)
    return json.loads(r.stdout)


tab = lambda m, id: next((t for t in m['tabs'] if t['id'] == id), {})
say('one', 'user', 'first question')
say('one', 'assistant', 'First answer.', 'end_turn')
say('two', 'user', 'other question')
server = start()
try:
    q = listen()
    assert until(q, lambda m: True)[1]['tabs'] == []
    # two sessions, a tab each, in the order they joined
    code, out = run('join', '--no-open', '--session', 'one')
    assert code == 0 and json.loads(out) == dict(page='http://screen.test/'), out
    m = until(q, lambda m: m['focus'] == 'one')[1]
    assert tab(m, 'one')['project'] == 'one' and tab(m, 'one')['latest'] == 1
    assert run('join', '--no-open', '--session', 'two')[0] == 0
    m = until(q, lambda m: m['focus'] == 'two')[1]
    assert [t['id'] for t in m['tabs']] == ['one', 'two'] and tab(m, 'two')['working'] and not tab(m, 'one')['working']
    assert run('join', '--no-open', '--session', 'nobody')[0] == 1
    # an answer is pushed at once, to its own tab only
    delays = []
    for i in range(5):
        t = time.time()
        say('two', 'assistant', f'Answer {i}.', 'end_turn')
        at, m = until(q, lambda m: tab(m, 'two')['latest'] == i + 1)
        delays.append(at - t)
    assert max(delays) < 1 and tab(m, 'one')['latest'] == 1 and m['focus'] is None
    # the server has the latest answer drawn; a question marks the tab
    until(q, lambda m: tab(m, 'one')['asks'] and not tab(m, 'one')['drawing'], 20)
    turn = ask('GET', '/s/one/turns/1')[1]
    assert 'First answer.' in turn['doc'] and turn['question']['ask'] == 'Go on?' and ask('GET', '/s/one/turns')[1][0]['ready']
    idle = lambda id: lambda m: not tab(m, id)['drawing'] and not tab(m, id)['problem'] and ask('GET', f'/s/{id}/turns')[1][-1]['ready']
    until(q, idle('two'), 20)
    assert 'Answer 4.' in ask('GET', '/s/two/turns/5')[1]['doc']
    first = jobs()[0]
    assert first['cwd'] == os.getcwd() and first['language'] == 'Ukrainian' and '--strict-mcp-config' in first['args']
    # who may ask, and for what
    own = dict(Origin='http://screen.test')
    assert ask('GET', '/health', Host='evil.test')[0] == 403
    assert ask('GET', '/health', X_Forwarded_For='127.0.0.1')[0] == 200
    assert ask('GET', '/s/one/turns/1', X_Forwarded_For='192.168.1.7')[0] == 403
    assert ask('GET', '/events', X_Forwarded_For='192.168.1.7, 127.0.0.1')[0] == 403
    assert ask('POST', '/s/one/close')[0] == 403 and ask('POST', '/s/one/close', Origin='http://evil.test')[0] == 403
    for bad in (dict(language='xx', auto=True), dict(language='uk'), dict(language='uk', auto='yes'), dict(language='same', auto=True)):
        assert ask('POST', '/settings', bad, **own)[0] == 400
    assert ask('POST', '/settings', dict(language='de', auto=True))[0] == 403 and len(ask('GET', '/languages')[1]) == 70
    names = [name for _, name, _ in ask('GET', '/languages')[1]]
    assert names == sorted(names)
    assert ask('GET', '/s/../turns')[0] == 404 and ask('GET', '/s/gone/turns')[0] == 404 and ask('GET', '/s/one/turns/99')[0] == 404
    assert 'id=tabs' in ask('GET', '/')[1]
    # a new language: pushed, and every tab's latest answer is translated, not drawn again
    before = len(jobs())
    assert ask('POST', '/settings', dict(language='de', auto=True), **own)[0] == 200
    until(q, lambda m: m['settings']['language'] == 'de' and idle('one')(m) and idle('two')(m), 20)
    assert len(jobs()) == before + 2 and all(j['language'] == 'German' and j['translate_from'] for j in jobs()[before:])
    # one tab switched to the original; then automatic translation off for all, and on again
    assert ask('POST', '/s/two/view', dict(translated='x'), **own)[0] == 400
    before = len(jobs())
    ask('POST', '/s/two/view', dict(translated=False, turn=5), **own)
    m = until(q, lambda m: not tab(m, 'two')['translated'])[1]
    assert tab(m, 'one')['translated']
    ask('POST', '/settings', dict(language='de', auto=False), **own)
    until(q, lambda m: not tab(m, 'one')['translated'])
    # the original of an answer drawn in translation is its text, at once and with nothing to draw
    turn = ask('GET', '/s/one/turns/1')[1]
    assert turn['doc'] is None and turn['units'][0][1] == 'First answer.' and ask('GET', '/s/one/turns')[1][0]['ready']
    ask('POST', '/settings', dict(language='uk', auto=True), **own)
    until(q, lambda m: tab(m, 'one')['translated'] and tab(m, 'two')['translated'])
    assert ask('GET', '/s/one/turns/1')[1]['language'] == 'uk' and len(jobs()) == before
    # what goes wrong is said, and tried again only when asked, or for the next answer
    flag('broken', True)
    say('two', 'assistant', 'Hard one.', 'end_turn')
    m = until(q, lambda m: tab(m, 'two')['problem'], 20)[1]
    assert tab(m, 'two')['problem'] == 'You have hit your limit' and not tab(m, 'two')['drawing'] and len(jobs()) == before + 1
    ask('POST', '/settings', dict(language='uk', auto=True), **own)
    time.sleep(.6)
    assert len(jobs()) == before + 1
    flag('broken', False)
    assert ask('POST', '/s/two/retry', **own)[0] == 200
    until(q, idle('two'), 20)
    # Claude silent: started anew by itself, and the page says so
    before = len(jobs())
    flag('stuck', True)
    say('one', 'assistant', 'Silent one.', 'end_turn')
    until(q, lambda m: tab(m, 'one')['again'] and tab(m, 'one')['drawing'], 20)
    until(q, lambda m: tab(m, 'one')['latest'] == 2 and idle('one')(m), 20)
    assert len(jobs()) == before + 2
    # typing /screen tries a failed one again
    flag('broken', True)
    say('one', 'assistant', 'Failed one.', 'end_turn')
    until(q, lambda m: tab(m, 'one')['problem'], 20)
    flag('broken', False)
    type_screen('one')
    until(q, lambda m: tab(m, 'one')['latest'] == 3 and idle('one')(m), 20)
    # /screen again and again, at once, and after leaving and coming back: nothing is added or drawn twice
    before, had = len(jobs()), ask('GET', '/s/one/turns')[1]
    many = [threading.Thread(target=type_screen, args=('one',)) for _ in range(4)]
    for t in many:
        t.start()
    for t in many:
        t.join()
    type_screen('one', 'stop')
    until(q, lambda m: 'one' not in [t['id'] for t in m['tabs']])
    type_screen('one')
    until(q, lambda m: 'one' in [t['id'] for t in m['tabs']] and idle('one')(m))
    time.sleep(1)
    assert len(jobs()) == before and ask('GET', '/s/one/turns')[1] == had
    # a server stopped while drawing takes its drawing with it, and the next one draws it once
    flag('slow', True)
    say('one', 'assistant', 'Cut off.', 'end_turn')
    until(q, lambda m: tab(m, 'one')['drawing'])
    time.sleep(1)
    server.terminate()
    server.wait()
    time.sleep(.5)
    left = subprocess.run(['pgrep', '-f', fake], capture_output=True, text=True).stdout.split()
    flag('slow', False)
    server = start()
    q = listen()
    until(q, lambda m: tab(m, 'one').get('latest') == 4 and idle('one')(m), 20)
    assert len(jobs()) == before + 2 and not left, (len(jobs()) - before, left)
    # a restarted server keeps the tabs, turns to none of them, and catches up
    server.terminate()
    server.wait()
    say('two', 'assistant', 'While down.', 'end_turn')
    server = start()
    q = listen()
    m = until(q, lambda m: len(m['tabs']) == 2 and tab(m, 'two')['latest'] == 7)[1]
    assert m['focus'] is None and tab(m, 'one')['latest'] == 4
    until(q, idle('two'), 20)
    # /screen typed: Claude never sees it, and its session's tab is turned to; a brand new session has no transcript yet
    said = type_screen('one')
    assert said['decision'] == 'block' and said['reason'] == 'Screen: http://screen.test/', said
    until(q, lambda m: m['focus'] == 'one')
    assert type_screen('new')['reason'] == 'Screen: http://screen.test/'
    until(q, lambda m: m['focus'] == 'new' and tab(m, 'new')['latest'] is None)
    say('new', 'user', 'hello')
    say('new', 'assistant', 'Hello.', 'end_turn')
    until(q, lambda m: tab(m, 'new')['latest'] == 1 and idle('new')(m), 20)
    # closing takes the tab away, ends a drawing under way, and keeps the drawings
    flag('slow', True)
    say('new', 'assistant', 'Slow.', 'end_turn')
    until(q, lambda m: tab(m, 'new')['drawing'] and tab(m, 'new')['latest'] == 2)
    time.sleep(.7)
    assert type_screen('new', 'stop')['reason'] == 'Screen: stopped'
    until(q, lambda m: [t['id'] for t in m['tabs']] == ['two', 'one'])
    time.sleep(1.2)
    assert not subprocess.run(['pgrep', '-f', fake], capture_output=True).stdout
    flag('slow', False)
    assert ask('POST', '/s/one/close', **own)[0] == 200
    run('close', '--session', 'two')
    until(q, lambda m: m['tabs'] == [])
    assert os.path.exists(first['write']['scene']) and 'stop' in run('wait', '--drawer', '1', '--session', 'one')[1]
    # installing adds one hook and the skill's link, twice changes nothing, and removing leaves the rest
    config = home + '/.claude/settings.json'
    mine = {'model': 'x', 'hooks': {'UserPromptExpansion': [{'matcher': 'translate', 'hooks': [{'type': 'command', 'command': 'mine'}]}], 'Stop': []}}
    write_json(config, mine)
    env.pop('CLAUDE_CONFIG_DIR', None)
    run('install')
    once = json.load(open(config))
    run('install')
    assert json.load(open(config)) == once and [e['matcher'] for e in once['hooks']['UserPromptExpansion']] == ['translate', 'screen']
    assert os.path.exists(home + '/.claude/skills/screen/SKILL.md') and once['model'] == 'x'
    run('uninstall')
    assert json.load(open(config)) == mine and not os.path.lexists(home + '/.claude/skills/screen')
    # join starts a server that is not running, at the same address
    server.terminate()
    server.wait()
    code, out = run('join', '--no-open', '--session', 'one')
    started = subprocess.run(['pgrep', '-f', f'screen.py serve --port {port} '], capture_output=True, text=True).stdout.split()
    assert code == 0 and json.loads(out)['page'] == 'http://screen.test/' and len(started) == 1, (out, started)
    os.kill(int(started[0]), 15)
    # the example passes its own check
    from store import Session
    from follow import units
    from check import check
    x = Session('example')
    os.makedirs(x.turn_path(1))
    text = open('example/answer.md').read()
    write_json(x.turn_path(1, 'answer.json'), dict(n=1, key='x', text=text, units=units(text), ask=None))
    for name in ('scene.html', 'question.json'):
        shutil.copy('example/' + name, x.turn_path(1, name.replace('.', '.en.')))
    assert check(x, 1, 'en') == ([], []), check(x, 1, 'en')
    assert x.height(1, 'en') == 720
    if len(sys.argv) > 1:
        shutil.copy(x.turn_path(1, 'shot.en.png'), sys.argv[1])
    print('ok; an answer reached the page in', ', '.join(f'{d * 1000:.0f}' for d in delays), 'ms')
finally:
    server.kill()
