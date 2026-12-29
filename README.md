# Screen

Shows the answers of your Claude Code sessions as drawn screens, live on one page
in the browser, a tab per session. Each final answer is drawn by a
separate Claude process as a picture you grasp at a glance, translated to your language if you want.

## Install

Needs Python 3.9 or newer (no packages) and Google Chrome or Chromium, which
checks each drawing. Used on macOS; Linux is untested.

    git clone https://github.com/olesho/screen
    python3 screen/screen.py install

That links the `/screen` skill into `~/.claude/skills` and adds one hook to
`~/.claude/settings.json` (the file as it was is kept beside it, as
`settings.json.before-screen`). `uninstall` takes both out again.

Then type `/screen` in a Claude Code session. It starts the page's server at
http://127.0.0.1:7650, opens the page and adds the session, with its last answer.
The hook does it before Claude sees the command, so Claude takes no turn and writes
nothing; Claude Code itself shows a two-line notice with the page's address, titled
"operation blocked by hook". `/screen stop`, or closing the tab, removes the session.
The drawings are kept.

To update: `git pull`, `python3 screen.py install`, and restart the server
(`pkill -f "screen.py serve"`; the next `/screen` starts it).

- **Settings**, on the page: your language, and whether answers are translated to it
  by themselves. Each session's tab switches between the original and your language.
- **Tokens**: each drawing is one run of `claude -p` with your Claude Code login, about
  half a minute long, and so is each translation. Nothing runs between answers.
  Every new answer of an open tab is drawn: close the tabs you don't use.
- **What a drawing may do**: read this folder, write its own answer's files and run the
  two commands that check and show it. Your hooks, skills, MCP servers
  and settings are left out of it, but for how you sign in.
- **A gateway or a cloud provider**: drawings sign in as your sessions do, from `env`,
  `apiKeyHelper` and the like in `~/.claude/settings.json`. If you set it in your shell
  instead, start the server from there: type `/screen` in a session that has it. A
  project's own settings are not read.
- **Privacy**: the server listens on 127.0.0.1. Everything it shows is in `sessions/`,
  which git ignores: it holds your answers, so don't publish it.

## Another address, or a process manager

Optional. The server reads these when it starts:

- `PORT`, `SCREEN_URL`: the port, and the address you open behind a local proxy.
  Requests forwarded for another machine are refused, by `X-Forwarded-For`: use a
  proxy that sets that header itself, as Caddy does.
- `SCREEN_START`: the command that starts the server through your process manager;
  `/screen` runs it when the server is down.
- `SCREEN_CLAUDE`, `SCREEN_CHROME`: the paths of `claude` and Chrome, if they aren't found.
- `SCREEN_MODEL`: the model that draws; `sonnet` if not set.

After a change to the code, restart the server; open pages reload themselves.

## Files

- `screen.py`: the commands. `serve` is the server; `install` sets up `/screen`,
  `hook` is what it runs; `check` and `show` are for the process that draws.
- `server.py`: follows the transcript of every open session and pushes changes to
  the page (server-sent events, about 0.2 s). `page.html`: the page.
- `draw.py`: starts a `claude -p` for each drawing, two at once at most.
- `follow.py`: reads a transcript. `store.py`: what is on disk, all the server and
  the drawings share. `check.py`: checks a drawing. `languages.py`: the languages.
- `GUIDE.md`: what the drawing process is told. `kit.css`, `kit.js`: the base of every
  drawing. `example/`: a made-up answer and its drawing.
- `skill/`: the `/screen` skill, for when you ask in words or the hook isn't installed.

Tests: `python3 test_follow.py`, `python3 test_server.py`.

MIT license.
