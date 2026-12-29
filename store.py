"""What is on disk: sessions/<id>/ with its answers, drawings and small flag files.

The server and each session's drawer share only these files:
  open            the session has a tab
  drawer.json     the number of the drawer in charge; an earlier one stops
  alive           touched while a drawer waits or draws
  changed         touched when a drawing or a flag changed: the server pushes it to the page
  focus           touched when the session joins: the page turns to its tab
  view.json       translated: this tab's own choice, if any; turn: an earlier turn asked for
  turns/NNNN/     answer.json, then per language scene, question, shot, shown…
sessions/settings.json holds the language and whether answers are translated to it by themselves.
"""
import json
import os
import re
import time

from languages import NAMES

HERE = os.path.dirname(os.path.abspath(__file__))
SESSIONS = os.environ.get('SCREEN_SESSIONS') or os.path.join(HERE, 'sessions')
SETTINGS = os.path.join(SESSIONS, 'settings.json')
LANGS = {**NAMES, 'same': "the answer's own language"}
CSP = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; font-src data:"


def read(path, default=None):
    try:
        with open(path) as f:
            return f.read()
    except FileNotFoundError:
        return default


def read_json(path, default=None):
    text = read(path)
    return default if text is None else json.loads(text)


def write_json(path, value):
    tmp = f'{path}.{os.getpid()}.tmp'
    with open(tmp, 'w') as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def mtime(path):
    try:
        return os.path.getmtime(path)
    except FileNotFoundError:
        return 0


def script(text):
    """The language a text is written in, when it is plainly Ukrainian or English; else None."""
    text = re.sub(r'```.*?```|`[^`]*`', ' ', text.lower(), flags=re.S)
    words = re.findall(r"[^\W\d_]+", text)
    cyrillic = len(re.findall('[а-яіїєґ]', text))
    if cyrillic > len(re.findall('[a-z]', text)):
        return 'uk' if re.search('[іїєґ]', text) and not re.search('[ыэъёў]', text) else None
    common = {'the', 'is', 'and', 'to', 'of', 'it', 'in', 'not', 'yes', 'no', 'this', 'that', 'for', 'with', 'are', 'done', 'you', 'i', 'was', 'on'}
    foreign = sum(not w.isascii() for w in words)   # a quoted word or two is fine
    return 'en' if words and foreign <= len(words) * .06 and sum(w in common for w in words) >= len(words) * .08 else None


def is_heading(kind, text):
    return kind in ('th', 'h') or (kind == 'p' and bool(re.fullmatch(r'\*\*[^*]+\*\*', text) or re.search(r':(\*\*)?$', text)))


def settings():
    return {'language': 'uk', 'auto': True, **read_json(SETTINGS, {})}


def change_settings(language, auto):
    before = settings()
    write_json(SETTINGS, {'language': language, 'auto': auto})
    if auto != before['auto']:   # the new default holds for every tab
        for id in os.listdir(SESSIONS):
            if os.path.exists(os.path.join(SESSIONS, id, 'view.json')):
                os.remove(os.path.join(SESSIONS, id, 'view.json'))


class Session:
    def __init__(self, id):
        if not re.fullmatch(r'[\w-]+', id or ''):
            raise ValueError('which session? pass --session ID')
        self.id = id
        self.dir = os.path.join(SESSIONS, id)

    # flag files
    def path(self, name):
        return os.path.join(self.dir, name)

    def touch(self, name):
        os.makedirs(self.dir, exist_ok=True)
        with open(self.path(name), 'w'):
            pass

    def drop(self, name):
        try:
            os.remove(self.path(name))
        except FileNotFoundError:
            pass

    def has(self, name):
        return os.path.exists(self.path(name))

    def drawing(self):
        """Is a drawer at work or waiting? It touches alive every second while it waits."""
        return time.time() - mtime(self.path('alive')) < 300

    def drawer(self):
        return read_json(self.path('drawer.json'), 0)

    # turns
    def turn_path(self, n, name=''):
        return os.path.join(self.dir, 'turns', f'{n:04d}', name)

    def all_turns(self):
        try:
            return sorted(int(x) for x in os.listdir(self.path('turns')) if x.isdigit())
        except FileNotFoundError:
            return []

    def turns(self):
        return [n for n in self.all_turns() if not os.path.exists(self.turn_path(n, 'hidden'))]

    def answer(self, n):
        return read_json(self.turn_path(n, 'answer.json'))

    def shown(self, n, lang):
        return read_json(self.turn_path(n, f'shown.{lang}.json'))

    def ready(self, n):
        langs = [m[1] for f in os.listdir(self.turn_path(n)) if (m := re.fullmatch(r'shown\.([\w-]+)\.json', f))]
        return {lang: self.shown(n, lang) for lang in langs}

    def view(self):
        return read_json(self.path('view.json'), {})

    def translated(self):
        own = self.view().get('translated')
        return settings()['auto'] if own is None else own

    def original(self, n):
        """A translation to the language it is written in would be the same drawing, so they share a name."""
        return script(self.answer(n)['text']) or 'same'

    def want(self, n):
        """The language turn n is to be shown in."""
        return settings()['language'] if self.translated() else self.original(n)

    def as_text(self, n):
        """The original of an answer drawn only in translation is its own text: nothing to draw, nothing to wait for."""
        ready = self.ready(n)
        return bool(ready) and not self.translated() and self.want(n) not in ready

    def set_view(self, translated=None, turn=None):
        view = self.view()
        if translated is not None:
            view['translated'] = translated
        view['turn'] = turn if turn in self.turns() else None
        write_json(self.path('view.json'), view)
        self.touch('changed')

    def height(self, n, lang):
        return read_json(self.turn_path(n, f'height.{lang}.json'), 720)

    def scene_page(self, n, lang, extra=''):
        """The scene as a page of its own: no outside requests, on the base of kit.css and kit.js."""
        kit = lambda name: read(os.path.join(HERE, name))
        return (f'<!doctype html><meta http-equiv="Content-Security-Policy" content="{CSP}"><meta charset=utf-8>'
                f'<style>{kit("kit.css")}#s{{height:{self.height(n, lang)}px}}</style>'
                f'<body><div id=s>{read(self.turn_path(n, f"scene.{lang}.html"), "")}</div><script>{kit("kit.js")}</script>{extra}')

    # what the page asks for
    def view_turns(self):
        out = []
        for n in self.turns():
            ready, want = self.ready(n), self.want(n)
            out.append(dict(n=n, shown=max((x['at'] for x in ready.values()), default=None), ready=want in ready or self.as_text(n),
                            language=want, native=self.original(n) == settings()['language'],
                            skipped=os.path.exists(self.turn_path(n, 'skipped'))))
        return out

    def view_turn(self, n):
        a, ready, want = self.answer(n), self.ready(n), self.want(n)
        lang = want if want in ready else None if self.as_text(n) else max(ready, key=lambda k: ready[k]['at'], default=None)
        return dict(n=n, language=lang, prompt=a['prompt'][:400], text=a['text'], ask=a['ask'],
                    units=[[k, t, is_heading(k, t)] for k, t in a['units']],
                    doc=self.scene_page(n, lang) if lang else None,
                    question=read_json(self.turn_path(n, f'question.{lang}.json')) if lang else None)

    def asks(self):
        """Does the latest answer ask the person something?"""
        turns = self.turns()
        if not turns:
            return False
        n = turns[-1]
        questions = [read_json(self.turn_path(n, f'question.{lang}.json'), {}) for lang in self.ready(n)]
        return bool(self.answer(n)['ask'] or any(q.get('ask') for q in questions))
