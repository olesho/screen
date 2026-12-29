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

from store import HERE, LANGS, read, read_json, write_json

SLOTS = threading.BoundedSemaphore(2)   # drawings at once, over all sessions
LIMIT = 300                             # seconds for one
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
            '--output-format', 'json']


class Drawer:
    """One session's drawings, one at a time."""

    def __init__(self, session):
        self.session = session
        self.busy, self.problem, self.failed = False, None, None

    def look(self):
        """Something changed: start the next drawing if there is one."""
        if self.busy:
            return
        what = todo(self.session)
        if what is None or what != self.failed:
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
            with SLOTS:
                for _ in range(2):
                    if not s.has('open'):
                        return
                    for name in DRAFTS:
                        if os.path.exists(s.turn_path(n, name % lang)):
                            os.remove(s.turn_path(n, name % lang))
                    write_json(s.turn_path(n, f'started.{lang}.json'), time.time())
                    problem = self.run(n, lang)
                    if s.shown(n, lang) or problem and problem[1]:
                        break
            if s.shown(n, lang):
                problem = None
        except Exception as e:   # whatever it is, the page says so and the text stays readable
            problem = (f'{type(e).__name__}: {e}', True)
        finally:
            self.problem = problem and problem[0]
            self.failed = (n, lang) if problem else None
            self.busy = False
            if s.has('open'):
                s.touch('changed')

    def run(self, n, lang):
        """Returns None, or (what went wrong, whether trying again is pointless)."""
        s = self.session
        if not claude():
            return 'the claude command was not found; set SCREEN_CLAUDE to its path', True
        env = {k: v for k, v in os.environ.items() if k not in ('CLAUDECODE', 'CLAUDE_CODE_SESSION_ID', 'CLAUDE_CODE_CHILD_SESSION',
                                                                'CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_CODE_SESSION_ATTENDED')}
        env.update(login()[0])   # not on the command line, where other users could read a token
        p = subprocess.Popen(command(s, n), cwd=HERE, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, start_new_session=True)
        out = {}
        talk = threading.Thread(target=lambda: out.update(zip(('out', 'err'), p.communicate(
            'Draw this answer.\n\n' + json.dumps(job(s, n, lang), ensure_ascii=False, indent=1)))), daemon=True)
        talk.start()
        end = time.time() + LIMIT
        while talk.is_alive() and time.time() < end and s.has('open'):
            talk.join(.5)
        late = talk.is_alive()
        if late:
            os.killpg(p.pid, signal.SIGKILL)
            talk.join(5)
        try:
            result = json.loads(out.get('out') or '')
            result = result[-1] if isinstance(result, list) else result
        except ValueError:
            result = {}
        write_json(s.turn_path(n, f'drawer.{lang}.json'), dict(result=result, err=(out.get('err') or '')[-2000:], code=p.returncode))
        if late:
            return f'no drawing after {LIMIT // 60} minutes', True
        said = str(result.get('result') or out.get('err') or 'the drawer said nothing').strip()
        if result.get('is_error') or not result:
            return said[:200], bool(result)
        return 'the drawing did not pass its check', False
