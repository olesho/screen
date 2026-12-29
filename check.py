"""Checks a drawing before it goes on the page, in headless Chrome."""
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

from store import is_heading, read, read_json, write_json

CHROMES = ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/Applications/Chromium.app/Contents/MacOS/Chromium',
           'google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser']
TALLEST = 2400
AUDIT = '''<script>addEventListener('load',()=>setTimeout(()=>{const s=document.getElementById('s');s.style.transform='none';const R=[],out=[];let low=0;{const w=document.createTreeWalker(s,NodeFilter.SHOW_TEXT);let t;while(t=w.nextNode()){if(!t.data.trim()||/^(STYLE|SCRIPT)$/.test(t.parentElement.tagName))continue;const r=document.createRange();r.selectNodeContents(t);for(const b of r.getClientRects())if(b.width>1)low=Math.max(low,b.bottom)}}const H=low>721?Math.ceil(low)+40:720;s.style.height=H+'px';if(H>2400)out.push('too long: '+H+'px high, at most 2400');const w=document.createTreeWalker(s,NodeFilter.SHOW_TEXT);let t;
while(t=w.nextNode()){const e=t.parentElement;if(!t.data.trim()||/^(STYLE|SCRIPT)$/.test(e.tagName))continue;const cs=getComputedStyle(e);if(parseFloat(cs.fontSize)<13.9)out.push('too small ('+cs.fontSize+'): '+t.data.trim().slice(0,50));const r=document.createRange();r.selectNodeContents(t);for(const b of r.getClientRects()){if(b.width<2)continue;if(b.right>1281||b.bottom>H+1||b.left<-1||b.top<-1)out.push('off screen: '+t.data.trim().slice(0,60));R.push([b,t.data.trim().slice(0,40),e])}}
for(let i=0;i<R.length;i++)for(let j=i+1;j<R.length;j++){const a=R[i][0],b=R[j][0];if(R[i][2]!==R[j][2]&&Math.min(a.right,b.right)-Math.max(a.left,b.left)>5&&Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>7)out.push('text overlaps: "'+R[i][1]+'" and "'+R[j][1]+'"')}
const p=document.createElement('pre');p.id='audit';p.textContent=JSON.stringify([H,[...new Set(out)].slice(0,20)]);document.body.append(p)},300))</script>'''


def browser():
    found = os.environ.get('SCREEN_CHROME') or next((p for name in CHROMES if (p := shutil.which(name))), None)
    if not found:
        raise SystemExit('checking a drawing needs Google Chrome or Chromium; set SCREEN_CHROME to its path')
    return found


def chrome(args, height=720):
    profile = tempfile.mkdtemp()
    try:
        return subprocess.run([browser(), '--headless=new', '--use-mock-keychain', '--password-store=basic', '--force-prefers-reduced-motion', '--hide-scrollbars', '--disable-gpu',
                               '--no-first-run', '--disable-extensions', '--disable-background-networking',
                               '--disable-component-update', '--disable-sync', '--no-default-browser-check',
                               f'--user-data-dir={profile}', f'--window-size=1280,{height}', '--virtual-time-budget=2500', *args],
                              capture_output=True, text=True, timeout=40).stdout
    finally:
        shutil.rmtree(profile, ignore_errors=True)


def facts(answer):
    """The numbers and `code` names of an answer."""
    prose = re.sub(r'```.*?```', ' ', answer, flags=re.S)
    rest = re.sub(r'\]\([^)]+\)', ']', re.sub(r'^\s*\d+\.\s', '', re.sub(r'`[^`\n]+`', ' ', prose), flags=re.M))
    return set(re.findall(r'`([^`\n]+)`', prose)) | set(re.findall(r'(?<![\w.#])#?\d[\d.,]*\d|(?<![\w.#])\d', rest))


def norm(text):
    return re.sub(r'[\s,"\'“”«»]+', ' ', text.lower()).strip()


def check(session, n, lang):
    """(errors, notes): errors block show. From the third check on, looks no longer do: a person is waiting."""
    path = lambda name: session.turn_path(n, name)
    answer, scene, errors, notes = session.answer(n), read(path(f'scene.{lang}.html')), [], []
    if answer is None:
        return ['no such turn'], []
    if scene is None:
        return [f'scene.{lang}.html is missing'], []
    count = read_json(path(f'checks.{lang}.json'), 0)
    write_json(path(f'checks.{lang}.json'), count + 1)

    try:
        question = read_json(path(f'question.{lang}.json'))
    except ValueError as e:
        question = {}
        errors.append(f'question file: {e}')
    if question is None:
        question = {}
        errors.append('the question file is missing: write {"ask": null} when the answer asks nothing')
    if question.get('ask'):
        options = question.get('options') or []
        if len(question['ask']) > 220:
            errors.append('question: ask is over 220 characters')
        if any(not o.get('label') for o in options):
            errors.append('question: an option without a label')
        if sum(bool(o.get('recommended')) for o in options) > 1:
            errors.append('question: more than one option recommended')
    elif answer['ask']:
        errors.append('the agent is waiting on a question: the question file must carry it')
    elif answer['text'].rstrip().rstrip('*_').endswith('?'):
        errors.append('the answer ends with a question: the question file must carry it')

    marks = re.findall(r'data-u=\\?(?:"([\d ]+)"|\'([\d ]+)\'|(\d+))', scene)
    seen = {int(x) for m in marks for x in ' '.join(m).split()} | set(question.get('units') or [])
    for i, (kind, text) in enumerate(answer['units']):
        if i not in seen and not is_heading(kind, text):
            errors.append(f'part {i} is not on the screen: {text[:80]}')
    unknown = [i for i in seen if i >= len(answer['units'])]
    if unknown:
        errors.append(f'data-u names parts that do not exist: {unknown}')
    raw = re.sub(r'<style.*?</style>', '', scene, flags=re.S)
    words = ' '.join(norm(html.unescape(re.sub(r'<[^>]+>', gap, raw))) for gap in (' ', '')) + norm(json.dumps(question, ensure_ascii=False))
    missing = sorted(f for f in facts(answer['text']) if norm(f) not in words)
    if missing:
        notes.append('names and numbers of the answer not found on the screen; add back any that matters: ' + ', '.join(missing))

    if os.path.exists(path(f'height.{lang}.json')):
        os.remove(path(f'height.{lang}.json'))
    with tempfile.TemporaryDirectory() as d, ThreadPoolExecutor(2) as pool:
        audit, page = d + '/audit.html', d + '/page.html'

        def shoot(height):
            with open(page, 'w') as f:
                f.write(session.scene_page(n, lang))
            chrome(['--screenshot=' + path(f'shot.{lang}.png'), 'file://' + page], height)

        with open(audit, 'w') as f:
            f.write(session.scene_page(n, lang, AUDIT))
        shot = pool.submit(shoot, 720)
        found = re.search(r'<pre id="audit">(.*?)</pre>', chrome(['--dump-dom', 'file://' + audit]), re.S)
        shot.result()
        height, looks = json.loads(html.unescape(found[1])) if found else (720, [])
        if height > 720:   # a long answer: the page grows
            height = min(height, TALLEST)
            write_json(path(f'height.{lang}.json'), height)
            shoot(height)
    if not found:
        errors.append('the scene did not run in Chrome')
    if count >= 2:
        notes += ['still wrong, but shown anyway: ' + x for x in looks]
    else:
        errors += looks
    return errors, notes
