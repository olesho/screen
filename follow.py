"""Reads a Claude Code session's transcript as it grows: its final answers, open questions and title."""
import json
import os
import re
import time

from store import write_json


def units(answer):
    """An answer in numbered parts: [kind, text]."""
    out, code, para = [], None, []
    lines = answer.split('\n')
    is_rule = lambda s: bool(re.match(r'^\|[\s\-|:]+$', s.strip()))

    def flush():
        if para:
            out.append(['p', ' '.join(para)])
            para.clear()

    for i, line in enumerate(lines):
        s = line.strip()
        if code is not None:
            if s.startswith('```'):
                out.append(['code', '\n'.join(code)])
                code = None
            else:
                code.append(line)
        elif s.startswith('```'):
            flush()
            code = []
        elif not s:
            flush()
        elif s.startswith('|'):
            flush()
            if not is_rule(s):
                out.append(['th' if i + 1 < len(lines) and is_rule(lines[i + 1]) else 'tr', s])
        elif re.match(r'^#+\s', s):
            flush()
            out.append(['h', s.lstrip('# ')])
        elif re.match(r'^(\d+\.|[-*])\s', s):
            flush()
            out.append(['li2' if line.startswith('  ') else 'li', s])
        else:
            para.append(s)
    flush()
    if code:
        out.append(['code', '\n'.join(code)])
    return out


class Follow:
    def __init__(self, session, path):
        self.session, self.path = session, path
        self.pos, self.first = 0, True
        self.prompt, self.working, self.quiet = '', False, False
        self.asks, self.found = {}, []
        self.title = self.named = self.project = ''

    def add(self, key, text, ask, at, prompt):
        s = self.session
        for n in s.turns()[-3:]:
            if s.answer(n)['key'] == key:
                return
        n = (s.all_turns() or [0])[-1] + 1
        os.makedirs(s.turn_path(n))
        write_json(s.turn_path(n, 'answer.json'), dict(n=n, key=key, at=at, captured=time.time(), prompt=prompt,
                                                       text=text, units=units(text), ask=ask))

    def mute(self, key):
        """The screen's own replies are not answers: never drawn, and hidden if an older version drew them."""
        for n in self.session.turns():
            if self.session.answer(n)['key'] == key:
                with open(self.session.turn_path(n, 'hidden'), 'w'):
                    pass

    def line(self, d):
        kind = d.get('type')
        if kind in ('ai-title', 'custom-title'):
            if kind == 'custom-title':   # the person's own name for the session wins
                self.named = d.get('customTitle') or ''
            self.title = self.named or d.get('aiTitle') or self.title
            return
        if d.get('cwd') and not self.project:
            self.project = os.path.basename(d['cwd'])
        if d.get('isSidechain') or d.get('isMeta') or kind not in ('user', 'assistant'):
            return
        message = d.get('message') or {}
        content = message.get('content')
        blocks = [dict(type='text', text=content)] if isinstance(content, str) else content or []
        text = ''.join(b.get('text', '') for b in blocks if b.get('type') == 'text').strip()
        if kind == 'user':
            for b in blocks:
                if b.get('type') == 'tool_result':
                    self.asks.pop(b.get('tool_use_id'), None)
            if text and not text.startswith('Caveat'):
                self.quiet = bool(re.search('<command-name>/screen<', text))
            if self.quiet:
                self.working = False
            elif text.startswith('[Request'):
                self.working = False
            elif text and not text.startswith('Caveat'):
                if not text.startswith('<'):
                    self.prompt = text
                self.working = True
                self.asks.clear()
            return
        for b in blocks:
            if b.get('type') == 'tool_use' and b['name'] == 'AskUserQuestion':
                self.asks[b['id']] = (b['input'].get('questions') or [], d.get('timestamp'))
        if text and message.get('stop_reason') == 'end_turn':
            self.working = False
            if self.quiet or re.fullmatch(r'Screen: [^\n]*', text):
                self.mute(d['uuid'])
            else:
                self.found.append((d['uuid'], text, None, d.get('timestamp'), self.prompt))

    def poll(self):
        """Read what was added. Returns whether anything was."""
        size = os.path.getsize(self.path)
        if size < self.pos:
            self.pos = 0
        if size == self.pos:
            return False
        with open(self.path, 'rb') as f:
            f.seek(self.pos)
            data = f.read()
        cut = data.rfind(b'\n') + 1
        self.pos += cut
        for raw in data[:cut].splitlines():
            try:
                self.line(json.loads(raw))
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
        found, self.found = self.found, []
        if self.first:   # joining: the latest answer; after a restart of the server: those it missed
            self.first = False
            turns = self.session.turns()
            known = self.session.answer(turns[-1])['key'] if turns else None
            at = next((i for i, x in enumerate(found) if x[0] == known), None)
            found = found[-1:] if at is None else found[at + 1:]
        for x in found:
            self.add(*x)
        for key, (questions, at) in list(self.asks.items()):
            text = '\n\n'.join(q.get('question', '') + '\n\n' + '\n'.join(
                f"- **{o.get('label', '')}**: {o.get('description', '')}" for o in q.get('options', [])) for q in questions)
            self.add(key, text, questions, at, self.prompt)
        return cut > 0

    def busy(self):
        """Working, and not waiting on a question. A session closed mid-turn stops counting after an hour."""
        return self.working and not self.asks and time.time() - os.path.getmtime(self.path) < 3600
