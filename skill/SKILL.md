---
name: screen
description: Show this session's answers as drawn screens, live in the browser, in a tab of its own. Use when the user runs /screen, says "start the screen", "show this on the screen", or "stop the screen".
argument-hint: "[stop]"
---

# Screen

(Typed as `/screen`, this is done by a hook and never reaches you. You read it when
the user asked in words, or the hook is not installed.)

Run the command yourself; never ask the user to. Write no text before it.

- Start: `python3 "${CLAUDE_SKILL_DIR}/../screen.py" join --session ${CLAUDE_SESSION_ID}`
- Stop (`stop`, "stop the screen"): `python3 "${CLAUDE_SKILL_DIR}/../screen.py" close --session ${CLAUDE_SESSION_ID}`

The page's server has the answers drawn; there is nothing more to start. Reply with
exactly one line and nothing else: `Screen: <page>`, `Screen: stopped`, or, if the
command failed, `Screen: ` and the error. If the user also asked for other work, do it
and answer as usual, without mentioning the screen.
