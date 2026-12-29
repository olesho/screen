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
    while True:
        at, m = q.get(timeout=max(.01, end - time.time()))
        if test(m):
            return at, m


def start():
    p = subprocess.Popen([sys.executable, 'screen.py', 'serve'], env=env, stdout=subprocess.PIPE, text=True)
    p.stdout.readline()
    return p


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
    assert code == 0 and json.loads(out) == dict(page='http://screen.test/', drawer=1, guide=os.path.abspath('GUIDE.md')), out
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
    # a drawing too, and a question marks the tab
    job = json.loads(run('wait', '--timeout', '1', '--drawer', '1', '--session', 'one')[1])
    assert job['turn'] == 1 and ask('GET', '/s/one/turns/1')[1]['doc'] is None
    open(job['write']['scene'], 'w').write('<h1 data-u=0>First answer.</h1>')
    open(job['write']['question'], 'w').write('{"ask":"Go on?","options":[]}')
    code, out = run('show', '1', 'uk', '--drawer', '1', '--session', 'one')
    assert code == 0, out
    until(q, lambda m: tab(m, 'one')['asks'])
    turn = ask('GET', '/s/one/turns/1')[1]
    assert 'First answer.' in turn['doc'] and turn['question']['ask'] == 'Go on?' and ask('GET', '/s/one/turns')[1][0]['ready']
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
    # a new language: pushed, and every drawer is asked to translate its latest answer
    next_job = lambda id: json.loads(run('wait', '--timeout', '0', '--session', id)[1])
    assert ask('POST', '/settings', dict(language='de', auto=True), **own)[0] == 200
    m = until(q, lambda m: m['settings']['language'] == 'de' and tab(m, 'one')['rev'] > 0)[1]
    j = next_job('one')
    assert j['language'] == 'German' and j['translate_from'] and j['check'].split()[4] == 'de' and next_job('two')['language'] == 'German'
    # one tab switched to the original; then automatic translation off for all, and on again
    assert ask('POST', '/s/two/view', dict(translated='x'), **own)[0] == 400
    ask('POST', '/s/two/view', dict(translated=False, turn=5), **own)
    m = until(q, lambda m: not tab(m, 'two')['translated'])[1]
    assert tab(m, 'one')['translated'] and next_job('two')['language'] == "the answer's own language"
    ask('POST', '/settings', dict(language='de', auto=False), **own)
    until(q, lambda m: not tab(m, 'one')['translated'])
    # the original of an answer drawn in translation is its text, at once and with nothing to draw
    turn = ask('GET', '/s/one/turns/1')[1]
    assert turn['doc'] is None and turn['units'][0][1] == 'First answer.' and ask('GET', '/s/one/turns')[1][0]['ready'] and 'nothing_yet' in next_job('one')
    ask('POST', '/settings', dict(language='uk', auto=True), **own)
    m = until(q, lambda m: tab(m, 'one')['translated'] and tab(m, 'two')['translated'])[1]
    assert ask('GET', '/s/one/turns')[1][0]['ready'] and 'nothing_yet' in next_job('one')
    # a restarted server keeps the tabs, turns to none of them, and catches up
    server.terminate()
    server.wait()
    say('two', 'assistant', 'While down.', 'end_turn')
    server = start()
    q = listen()
    m = until(q, lambda m: len(m['tabs']) == 2 and tab(m, 'two')['latest'] == 6)[1]
    assert m['focus'] is None and tab(m, 'one')['latest'] == 1
    # joining again replaces the drawer; closing takes the tab away and ends it
    assert json.loads(run('join', '--no-open', '--session', 'one')[1])['drawer'] == 2
    until(q, lambda m: m['focus'] == 'one')
    assert 'took over' in run('wait', '--drawer', '1', '--session', 'one')[1]
    assert run('check', '1', 'uk', '--drawer', '1', '--session', 'one')[0] == 1
    assert ask('POST', '/s/one/close', **own)[0] == 200
    until(q, lambda m: [t['id'] for t in m['tabs']] == ['two'])
    assert 'closed' in run('wait', '--drawer', '2', '--session', 'one')[1]
    run('close', '--session', 'two')
    until(q, lambda m: m['tabs'] == [])
    assert os.path.exists(job['write']['scene'])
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
