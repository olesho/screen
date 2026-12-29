"""python3 test_follow.py: the follower on a made-up transcript."""
import json,os,tempfile
d=tempfile.mkdtemp();os.environ['SCREEN_SESSIONS']=d
import store,follow,draw
s=store.Session('x');os.makedirs(s.path('turns'));p=d+'/t.jsonl';open(p,'w').close();f=follow.Follow(s,p);f.poll();f.first=False;k=0
def put(typ,content,stop=None,model=None,**x):
    global k;k+=1
    with open(p,'a') as o:o.write(json.dumps(dict(type=typ,uuid=str(k),message=dict(content=content,stop_reason=stop,model=model),**x))+'\n')
    f.poll()
A=lambda n:s.answer(n)
put('user','do it');assert f.working and s.turns()==[]
put('assistant',[dict(type='text',text='let me look')],'tool_use');assert s.turns()==[]
put('assistant',[dict(type='text',text='subagent done')],'end_turn',isSidechain=True);assert s.turns()==[]
put('assistant',[dict(type='tool_use',id='q1',name='AskUserQuestion',input=dict(questions=[dict(question='Which?',options=[dict(label='A',description='a'),dict(label='B',description='b')])]))],'tool_use')
assert s.turns()==[1] and A(1)['ask'][0]['question']=='Which?' and len(A(1)['units'])==3
f.poll();assert s.turns()==[1]
put('user',[dict(type='tool_result',tool_use_id='q1',content='A')]);assert not f.asks
put('assistant',[dict(type='text',text='Done.\n\n- one `x`\n- two')],'end_turn');assert s.turns()==[1,2] and A(2)['prompt']=='do it' and not f.working and A(2)['ask'] is None
put('user','<task-notification>x</task-notification>');assert f.prompt=='do it' and f.working
with open(p,'a') as o:o.write('{"type":"assis')
f.poll();assert s.turns()==[1,2]
with open(p,'a') as o:o.write('tant"}\n'+''.join(json.dumps(x)+'\n' for x in [dict(type='user',uuid='u8',message=dict(content='first')),dict(type='assistant',uuid='u9',message=dict(content=[dict(type='text',text='Yes.')],stop_reason='end_turn')),dict(type='user',uuid='u10',message=dict(content='second'))]))
f.poll();assert A(3)['prompt']=='first' and f.prompt=='second' and f.working
# the screen's own turns are never drawn
def end(t):put('assistant',[dict(type='text',text=t)],'end_turn')
end('Real answer?');n=s.turns()[-1];assert A(n)['text']=='Real answer?'
put('user','<command-message>screen</command-message>\n<command-name>/screen</command-name>');assert not f.working
put('user',[dict(type='tool_result',tool_use_id='z',content='x')]);end('The screen is running.\n\nMy question is still open?');assert s.turns()[-1]==n
put('user','start the screen');end('Screen: http://127.0.0.1:7650/');assert s.turns()[-1]==n and not f.working
put('user','<command-name>/screen</command-name>');end('Screen is up.\n\nMore');put('user','start the screen');end('Screen: http://127.0.0.1:7650/');assert s.turns()[-1]==n
put('user','next');end('Next answer');m=s.turns()[-1];assert m==n+1 and A(m)['prompt']=='next'
def tool(id,name,**i):put('assistant',[dict(type='tool_use',id=id,name=name,input=i)],'tool_use')
m=s.turns()[-1]
# an older Claude Code: the skill's text is not marked as inserted, and the reply is chatty
put('user','<command-name>/screen</command-name>');put('user','Base directory for this skill: /x');end('The screen is up!\n\nAnything else?');assert s.turns()[-1]==m
# asked for the screen in words, and answered at length
put('user','start the screen please');tool('t1','Skill',skill='screen');tool('t2','Bash',command='python3 "/x/skill/../screen.py" join --session x');tool('t3','Agent',description=follow.DRAWER,prompt='Read');put('user',[dict(type='tool_result',tool_use_id='t3',content=[dict(type='text',text='launched. agentId: abc123 (internal)')])]);end('All set. The screen is running.\n\nMore?');assert s.turns()[-1]==m
# the drawer reports or stops, and the agent comments on it
put('user','Another Claude session sent a message: <agent-message from="abc123">done</agent-message>');end('The drawing agent stopped: no Chrome.');assert s.turns()[-1]==m
put('user','<task-notification><summary>Agent "Draw answers for the screen" finished</summary></task-notification>');end('It has finished.');assert s.turns()[-1]==m
# but other work, and other notifications, are answers
put('user','<task-notification>tests done</task-notification>');end('The tests pass.');assert s.turns()[-1]==m+1
put('user','fix it and start the screen');tool('t4','Edit',file_path='a');tool('t5','Bash',command='python3 screen.py join');end('Fixed it.');assert s.turns()[-1]==m+2
# the drawer's notification within a real turn, or beside the person's question, hides nothing
put('user','carry on');put('user','<task-notification><summary>Agent "Draw answers for the screen" finished</summary></task-notification>');end('Carried on.');assert s.turns()[-1]==m+3
put('user','<system-reminder>Agent "Draw answers for the screen" finished</system-reminder>\nWhy did it stop?');end('Because.');assert s.turns()[-1]==m+4
put('user','next');end('Next answer 2');m=s.turns()[-1];n=m-1
# one an older version drew is hidden, the answer before it is drawn, and numbers are not reused
f.mute(A(m)['key']);open(s.turn_path(n,'skipped'),'w').close()
assert s.turns()[-1]==n and draw.todo(s)==(n,'uk')
put('user','more');end('More');assert s.turns()[-1]==m+1
# commands with no turn leave nothing to wait for; a skill's is work once Claude writes; Claude Code's own replies end it
for c in '/clear','/exit','/model':
    put('user','<command-name>%s</command-name>\n<command-message>x</command-message>\n<command-args></command-args>'%c);assert not f.busy(),c
    put('user','<local-command-stdout>Bye!</local-command-stdout>');assert not f.busy(),c
put('assistant',[dict(type='text',text='No response requested.')],'stop_sequence',model='<synthetic>');assert not f.busy()
put('user','<command-message>fix</command-message>\n<command-name>/fix</command-name>\n<command-args>it</command-args>');put('assistant',[dict(type='text',text='on it')],'tool_use');assert f.busy() and f.prompt=='/fix it'
end('Fixed.');assert A(s.turns()[-1])['prompt']=='/fix it' and not f.busy()
put('user','go on');assert f.busy();put('assistant',[dict(type='text',text='API Error: x')],'stop_sequence',model='<synthetic>');assert not f.busy()
# such a command ends, so a notification after it starts a turn: the old drawer's end, told on resuming, is no answer
def told(what,id='abc123'):put('user','<task-notification><task-id>%s</task-id><summary>%s</summary></task-notification>'%(id,what))
stopped='Agent "Draw answers for the screen" was stopped';m=s.turns()[-1]
for output in True,False:
    put('user','<command-name>/exit</command-name>\n<command-message>exit</command-message>')
    if output:put('user','<local-command-stdout>Bye!</local-command-stdout>')
    told(stopped);end('A background task was stopped.');assert s.turns()[-1]==m and not f.busy()
put('user','<bash-input>ls</bash-input>');put('user','<bash-stdout>x</bash-stdout><bash-stderr></bash-stderr>');told(stopped);end('It was stopped.');assert s.turns()[-1]==m
put('user','<command-name>/exit</command-name>');told('Tests done','other1');end('The tests pass now.');assert s.turns()[-1]==m+1   # another task's news is an answer
put('user','<command-message>fix</command-message>\n<command-name>/fix</command-name>');told(stopped);end('Fixed again.');assert s.turns()[-1]==m+2   # a skill's turn is open from the start
# an answer comes with the three exchanges before it, a choice made in a dialog among them
put('user','which store?');end('Two options: 1. Redis 2. SQLite. Which?');put('user','the second');end('Done, I went with the second option.')
past=A(s.turns()[-1])['past'];assert len(past)==3 and past[-1]==dict(user='which store?',agent='Two options: 1. Redis 2. SQLite. Which?')
put('user','and the port?');put('assistant',[dict(type='tool_use',id='q9',name='AskUserQuestion',input=dict(questions=[dict(question='Port?',options=[dict(label='80',description='a')])]))],'tool_use');put('user',[dict(type='tool_result',tool_use_id='q9',content='Port? = 80')]);end('Set.')
past=A(s.turns()[-1])['past'];assert past[-1]['user']=='and the port?' and past[-1]['agent'].endswith('The user answered: Port? = 80') and past[-2]['user']=='the second'
assert len(follow.cut('x'*9000,3000))<3020 and draw.job(s,s.turns()[-1],'uk')['background']==past
# titles, and answers given while the server was down
put('ai-title',None);f.line(dict(type='ai-title',aiTitle='A'));assert f.title=='A'
f.line(dict(type='custom-title',customTitle='Mine'));f.line(dict(type='ai-title',aiTitle='B'));assert f.title=='Mine'
n=s.turns()[-1]
with open(p,'a') as o:
    for i in(1,2):o.write(json.dumps(dict(type='assistant',uuid='down%d'%i,message=dict(content=[dict(type='text',text='Down %d'%i)],stop_reason='end_turn')))+'\n')
g=follow.Follow(s,p);g.poll();assert [A(x)['text'] for x in s.turns()[-2:]]==['Down 1','Down 2'] and s.turns()[-1]==n+2
g=follow.Follow(s,p);g.poll();assert s.turns()[-1]==n+2
new=store.Session('new');g=follow.Follow(new,p);g.poll();assert [new.answer(x)['text'] for x in new.turns()]==['Down 2'] and new.answer(1)['past'][-1]['agent']=='Down 1'
# which language an answer is in
for text,lang in[('Done. The page is up and `foo` is in it.','en'),('Готово. Сторінка працює, і її видно.','uk'),('Fertig. Die Seite läuft und ist nicht im Netz sichtbar.',None),('Listo. La página está en marcha.',None),('Готово. Страница работает, это видно.',None),('Yes.','en')]:assert store.script(text)==lang,text
print('ok')
