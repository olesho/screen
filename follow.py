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


DRAWER = 'Draw answers for the screen'   # an older version's drawing agent, a subagent of the session
INSERTED = ('Base directory for this skill', '[SYSTEM NOTIFICATION', 'Another Claude session sent', 'Stop hook feedback', 'Caveat')
TAGGED = re.compile(r'<(task-notification|system-reminder|agent-message)\b.*?</\1>', re.S)


def is_screens(tool):
    """Is this tool call the screen's own: joining, closing, starting the drawer?"""
    given = tool.get('input') or {}
    return (tool.get('name') == 'Skill' and given.get('skill') == 'screen' or given.get('description') == DRAWER
            or bool(re.fullmatch(r'python3 +("[^"]*|\S*)screen\.py"? +(join|close)( +--session +\S+)?', str(given.get('command', '')).strip())))


def question(asked):
    return '\n\n'.join(q.get('question', '') + '\n\n' + '\n'.join(
        f"- **{o.get('label', '')}**: {o.get('description', '')}" for o in q.get('options', [])) for q in asked)


def cut(text, most):
    """The start, where the conclusion is, and the end, where the question is."""
    return text if len(text) <= most else text[:most * 2 // 3] + '\n[…]\n' + text[-most // 3:]


class Follow:
    def __init__(self, session, path):
        self.session, self.path = session, path
        self.pos, self.first = 0, True
        self.prompt, self.working, self.quiet = '', False, False
        self.command = ''   # typed last; Claude works on it only if it is a skill's
        self.asks, self.found = {}, []
        self.past = []   # the last three exchanges, so that the next answer can be understood
        self.open = False   # within a turn
        self.tools, self.starting, self.drawers = [], set(), set()   # this turn's tool calls; the screen's drawers
        self.title = self.named = self.project = ''

    def remember(self, said, answer):
        self.past = (self.past + [dict(user=cut(said, 600), agent=cut(answer, 3000))])[-3:]

    def add(self, key, text, ask, at, prompt, past=()):
        s = self.session
        for n in s.turns()[-3:]:
            if s.answer(n)['key'] == key:
                return
        n = (s.all_turns() or [0])[-1] + 1
        os.makedirs(s.turn_path(n))
        write_json(s.turn_path(n, 'answer.json'), dict(n=n, key=key, at=at, captured=time.time(), prompt=prompt,
                                                       text=text, units=units(text), ask=ask, past=list(past)))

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
        if d.get('isSidechain') or d.get('isMeta') or d.get('isCompactSummary') or kind not in ('user', 'assistant'):
            return
        message = d.get('message') or {}
        content = message.get('content')
        blocks = [dict(type='text', text=content)] if isinstance(content, str) else content or []
        text = ''.join(b.get('text', '') for b in blocks if b.get('type') == 'text').strip()
        if kind == 'user':
            for b in blocks:
                if b.get('type') == 'tool_result':
                    asked = self.asks.pop(b.get('tool_use_id'), None)
                    if asked:   # what the person chose
                        reply = b.get('content')
                        reply = reply if isinstance(reply, str) else ''.join(x.get('text', '') for x in reply or [])
                        self.remember(self.prompt, question(asked[0]) + '\n\nThe user answered: ' + reply)
                    if b.get('tool_use_id') in self.starting:
                        self.drawers |= set(re.findall(r'agentId: ([\w-]+)', json.dumps(b.get('content'))))
            typed = TAGGED.sub('', text).strip()
            if typed and not typed.startswith(INSERTED):   # the person's own words, whatever came with them
                self.quiet, self.tools, self.open = '/screen</command-name>' in typed, [], True
            elif text and not self.open:   # a notification that starts a turn; one within a turn changes nothing
                self.quiet, self.tools, self.open = DRAWER in text or any(x in text for x in self.drawers), [], True
            if not self.quiet and text.startswith(('<command-name>', '<local-command-', '<bash-')):
                self.open = False   # /exit, /model, !ls: no turn follows (a skill's command starts with <command-message>)
            if self.quiet:
                self.working = False
            elif text.startswith('[Request'):
                self.working = self.open = False
            elif text and not text.startswith(INSERTED):
                command = re.search(r'<command-name>(.*?)</command-name>', text, re.S)
                args = re.search(r'<command-args>(.*?)</command-args>', text, re.S)
                self.command = f"{command[1]} {args[1] if args else ''}".strip() if command else ''
                # /clear, /exit, /model and the like have no turn: what Claude writes tells
                self.working = not text.startswith(('<command-', '<local-command-', '<bash-'))
                if not text.startswith('<'):
                    self.prompt = text
                self.asks.clear()
            return
        if message.get('model') == '<synthetic>':   # Claude Code's own words: an error, "No response requested."
            self.working = self.open = False
            return
        if not self.quiet:
            self.working = True
            self.prompt, self.command = self.command or self.prompt, ''
        for b in blocks:
            if b.get('type') == 'tool_use':
                self.tools.append(is_screens(b))
                if (b.get('input') or {}).get('description') == DRAWER:
                    self.starting.add(b['id'])
            if b.get('type') == 'tool_use' and b['name'] == 'AskUserQuestion':
                self.asks[b['id']] = (b['input'].get('questions') or [], d.get('timestamp'))
        if text and message.get('stop_reason') == 'end_turn':
            self.working = self.open = False
            if self.quiet or self.tools and all(self.tools) or re.fullmatch(r'Screen: [^\n]*', text):
                self.mute(d['uuid'])
            else:
                self.found.append((d['uuid'], text, None, d.get('timestamp'), self.prompt, self.past))
                self.remember(self.prompt, text)

    def poll(self):
        """Read what was added. Returns whether anything was."""
        if not os.path.exists(self.path):
            return False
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
            self.add(key, question(questions), questions, at, self.prompt, self.past)
        return cut > 0

    def busy(self):
        """Working, and not waiting on a question. A session closed mid-turn stops counting after an hour."""
        return self.working and not self.asks and time.time() - os.path.getmtime(self.path) < 3600
