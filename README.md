# Screen

Shows the answers of your Claude Code sessions as drawn screens, live on one page
in the browser, a tab per session. Each final answer is drawn by a background
subagent as a picture you grasp at a glance, translated to your language if you want.

## Install

Needs Python 3.9 or newer (no packages) and Google Chrome or Chromium, which
checks each drawing. Used on macOS; Linux is untested.

    git clone https://github.com/olesho/screen
    ln -s "$PWD/screen/skill" ~/.claude/skills/screen

Then type `/screen` in a Claude Code session. It starts the page's server at
http://127.0.0.1:7650, opens the page and adds the session. Say "stop the screen"
there, or close the tab, to remove it. The drawings are kept.

- **Settings**, on the page: your language, and whether answers are translated to it
  by themselves. Each session's tab switches between the original and your language.
- **Tokens**: the subagent draws every answer, and while it waits it takes a small
  turn every 2.5 minutes, for up to 12 hours after the last answer. Close the tabs you don't use.
- **Privacy**: the server listens on 127.0.0.1. Everything it shows is in `sessions/`,
  which git ignores: it holds your answers, so don't publish it.

## Another address, or a process manager

Optional. The server reads these when it starts:

- `PORT`, `SCREEN_URL`: the port, and the address you open behind a local proxy.
  Requests forwarded for another machine are refused, by `X-Forwarded-For`: use a
  proxy that sets that header itself, as Caddy does.
- `SCREEN_START`: the command that starts the server through your process manager;
  `/screen` runs it when the server is down.
- `SCREEN_CHROME` (for the subagent): the path of Chrome, if it isn't found.

After a change to the code, restart the server; open pages reload themselves.

## Files

- `screen.py`: the commands. `serve` is the server; `join` and `close` are the
  skill's; `wait`, `check` and `show` are the drawer's (the subagent's).
- `server.py`: follows the transcript of every open session and pushes changes to
  the page (server-sent events, about 0.2 s). `page.html`: the page.
- `follow.py`: reads a transcript. `store.py`: what is on disk, all the server and
  the drawers share. `check.py`: checks a drawing. `languages.py`: the languages.
- `GUIDE.md`: how the drawer works and draws. `kit.css`, `kit.js`: the base of every
  drawing. `example/`: a made-up answer and its drawing.
- `skill/`: the `/screen` skill.

Tests: `python3 test_follow.py`, `python3 test_server.py`.

The drawer polls, each `wait` at most 150 seconds, because Claude Code moves a longer
command to the background, and a subagent that ends its turn to sleep wakes the
session it watches.

MIT license.
