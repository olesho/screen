"""Has each answer drawn: a separate `claude -p` per drawing, started by the server.

It may read this folder, write its own turn's files and run `check` and `show`: the
answer it draws is text from anywhere, so nothing it says can reach further. The
person's hooks, skills, MCP servers and settings are left out, but for how they sign in.
"""
import json
import os
import shutil
import signal
import subprocess
import threading
import time

from store import HERE, LANGS, mtime, read, read_json, write_json

SLOTS = threading.BoundedSemaphore(2)   # drawings at once, over all sessions
LIMIT = 300                             # seconds for one
STALL = float(os.environ.get('SCREEN_STALL') or 60)   # seconds without a word from Claude, and it is started anew
PAUSES = (0, .1, .4, 1)                 # before each try, in STALLs
DRAFTS = ('scene.%s.html', 'question.%s.json', 'checks.%s.json', 'height.%s.json')


def todo(s):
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
            return n, lang
    return None


def job(s, n, lang):
    """What the drawer is told about one drawing."""
    a, ready = s.answer(n), s.ready(n)
    files = lambda l: dict(scene=s.turn_path(n, f'scene.{l}.html'), question=s.turn_path(n, f'question.{l}.json'))
    old = max(ready, key=lambda k: ready[k]['at'], default=None)
    earlier = [k for k in s.turns() if k < n and s.ready(k)]
    command = lambda c: f'python3 screen.py {c} {n} {lang} --session {s.id}'
    return dict(language=LANGS[lang], write=files(lang), shot=s.turn_path(n, f'shot.{lang}.png'),
                check=command('check'), show=command('show'), translate_from=files(old) if old else None,
                user_prompt=a['prompt'][:1500], parts=[dict(u=i, kind=k, text=t) for i, (k, t) in enumerate(a['units'])],
                agent_question=a['ask'], background=[] if old else a.get('past', []),
                previous_scene=s.turn_path(earlier[-1], f'scene.{next(iter(s.ready(earlier[-1])))}.html') if earlier and not old else None)


def claude():
    found = os.environ.get('SCREEN_CLAUDE') or shutil.which('claude')
    for path in ('~/.local/bin/claude', '~/.claude/local/claude', '/opt/homebrew/bin/claude', '/usr/local/bin/claude'):
        found = found or (os.path.expanduser(path) if os.access(os.path.expanduser(path), os.X_OK) else None)
    return found


LOGIN = ('apiKeyHelper', 'awsAuthRefresh', 'awsCredentialExport', 'gcpAuthRefresh', 'forceLoginMethod', 'forceLoginOrgUUID')


def login():
    """How the person's Claude Code signs in, for a gateway or a cloud provider: (environment, settings)."""
    home = os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~/.claude')
    given = read_json(os.path.join(home, 'settings.json'), {})
    return {k: str(v) for k, v in (given.get('env') or {}).items()}, {k: given[k] for k in LOGIN if k in given}


def guide():
    parts = [read(os.path.join(HERE, 'GUIDE.md'))]
    for name in ('kit.css', 'example/answer.md', 'example/scene.html', 'example/question.json'):
        parts.append(f'# {name}\n\n```\n{read(os.path.join(HERE, name))}```')
    return '\n\n'.join(parts)


def command(s, n):
    allowed = [f'Read(/{HERE}/**)', f'Read(/{s.turn_path(n)}**)', f'Edit(/{s.turn_path(n)}**)',
               'Bash(python3 screen.py check *)', 'Bash(python3 screen.py show *)']
    return [claude(), '-p', '--model', os.environ.get('SCREEN_MODEL') or 'sonnet', '--system-prompt', guide(),
            '--tools', 'Bash,Read,Write,Edit', '--allowedTools', *allowed, '--permission-mode', 'dontAsk',
            '--setting-sources', '', '--settings', json.dumps(login()[1]), '--strict-mcp-config', '--disable-slash-commands', '--no-session-persistence',
            '--output-format', 'stream-json', '--include-partial-messages', '--verbose']


RUNNING = set()   # the processes at work


def stop(p):
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):   # it has ended
        pass


def stop_all(*_):
    """The server ends: a drawing left running would be paid for twice, since the next server starts it anew."""
    for p in list(RUNNING):
        stop(p)
    os._exit(0)


class Drawer:
    """One session's drawings, one at a time."""

    def __init__(self, session):
        self.session = session
        self.busy, self.problem, self.failed, self.failed_at = False, None, None, 0
        self.again = False   # Claude went silent, and this is another try

    def look(self):
        """Something changed: start the next drawing if there is one."""
        if self.busy:
            return
        what = todo(self.session)
        if what is None or what != self.failed or mtime(self.session.path('focus')) > self.failed_at:   # typing /screen tries again
            self.problem = self.failed = None
        if what and what != self.failed:
            self.busy = True
            threading.Thread(target=self.draw, args=what, daemon=True).start()

    def retry(self):
        self.failed = None
        self.session.touch('changed')

    def draw(self, n, lang):
        s, problem = self.session, None
        try:
            for pause in PAUSES:
                end = time.time() + pause * STALL
                while time.time() < end and s.has('open'):
                    time.sleep(.2)
                with SLOTS:
                    if not s.has('open'):
                        return
                    for name in DRAFTS:
                        if os.path.exists(s.turn_path(n, name % lang)):
                            os.remove(s.turn_path(n, name % lang))
                    write_json(s.turn_path(n, f'started.{lang}.json'), time.time())
                    problem = self.run(n, lang)
                if s.shown(n, lang) or problem[1]:
                    break
                self.again = True
            if s.shown(n, lang):
                problem = None
        except Exception as e:   # whatever it is, the page says so and the text stays readable
            problem = (f'{type(e).__name__}: {e}', True)
        finally:
            self.problem = problem and problem[0]
            self.failed, self.failed_at = (n, lang) if problem else None, time.time()
            self.busy = self.again = False
            if s.has('open'):
                s.touch('changed')

    def run(self, n, lang):
        """Returns (what went wrong if it is not on the screen now, whether trying again is pointless)."""
        s = self.session
        if not claude():
            return 'the claude command was not found; set SCREEN_CLAUDE to its path', True
        env = {k: v for k, v in os.environ.items() if k not in ('CLAUDECODE', 'CLAUDE_CODE_SESSION_ID', 'CLAUDE_CODE_CHILD_SESSION',
                                                                'CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_CODE_SESSION_ATTENDED')}
        env.update(login()[0])   # not on the command line, where other users could read a token
        p = subprocess.Popen(command(s, n), cwd=HERE, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, start_new_session=True)
        RUNNING.add(p)
        seen = dict(at=time.time(), tool=False, last='nothing', result={}, err='')

        def talk():
            try:
                p.stdin.write('Draw this answer.\n\n' + json.dumps(job(s, n, lang), ensure_ascii=False, indent=1))
                p.stdin.close()
            except OSError:   # it ended at once; it says why below
                pass
            for line in p.stdout:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                kind = d.get('type')
                if kind == 'result':
                    seen['result'] = d
                if kind in ('assistant', 'user', 'result') or kind == 'stream_event' and d['event'].get('type') != 'ping':
                    seen.update(at=time.time(), last=kind)   # its own notes, such as "trying to connect", are no progress
                if kind in ('assistant', 'user'):
                    seen['tool'] = kind == 'assistant' and any(b.get('type') == 'tool_use' for b in d['message']['content'])

        def complain():
            seen['err'] = p.stderr.read()[-2000:]

        threads = [threading.Thread(target=f, daemon=True) for f in (talk, complain)]
        for t in threads:
            t.start()
        end, stopped = time.time() + LIMIT, None
        while any(t.is_alive() for t in threads) and not stopped:
            threads[0].join(.2)
            now = time.time()
            if not s.has('open'):
                stopped = 'closed', True
            elif now > end:
                stopped = f'no drawing after {LIMIT // 60} minutes', True
            elif now - seen['at'] > STALL * (3 if seen['tool'] else 1):
                stopped = f'Claude did not answer ({len(PAUSES)} tries)', False
        if stopped:
            stop(p)
        for t in threads:
            t.join(5)
        p.wait()
        RUNNING.discard(p)
        result = seen['result']
        write_json(s.turn_path(n, f'drawer.{lang}.json'), dict(result=result, err=seen['err'], code=p.returncode, last=seen['last'],
                                                               stopped=stopped and stopped[0]))
        if stopped:
            return stopped
        if result.get('is_error') or not result:
            return str(result.get('result') or seen['err'] or 'the drawer said nothing').strip()[:200], bool(result)
        return 'the drawing did not pass its check', False
