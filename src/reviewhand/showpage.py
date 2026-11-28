"""A second view of the live audit trail, written for a person watching.

    python run.py monitor   ->   http://127.0.0.1:8765/show

Same data as the raw monitor page (it polls the same /events endpoint), but
each audit entry is shown as one plain sentence: who the comment is from,
what the agent checks, what it does, and how the comment ends.
Used for the demo video. Nothing here changes what the agent does.
"""

SHOW_PAGE = r"""<!doctype html><meta charset=utf-8><title>ReviewHand live</title>
<style>
*{box-sizing:border-box}
body{font:16px/1.45 "Segoe UI",system-ui,sans-serif;margin:0;background:#0d1020;color:#e9ebf5;overflow:hidden}
header{display:flex;gap:14px;align-items:center;padding:12px 22px;background:#161a31;border-bottom:1px solid #262c50}
header h1{font-size:19px;margin:0;flex:1;font-weight:600}
header h1 small{font-weight:400;color:#98a0c8;font-size:14px;margin-left:10px}
.pill{padding:5px 12px;border-radius:14px;background:#2a3158;font-size:14px;white-space:nowrap}
.pill.stop{background:#d7263d;font-weight:700}
#stopbtn{background:#d7263d;color:#fff;border:0;border-radius:7px;padding:9px 16px;font-weight:700;font-size:14px;cursor:pointer}
main{display:grid;grid-template-columns:44% 56%;height:505px}
section{padding:16px 22px;overflow:hidden}
#left{border-right:1px solid #262c50}
.label{color:#98a0c8;font-size:13px;letter-spacing:.06em;text-transform:uppercase;margin-bottom:8px}
#who{font-size:18px;font-weight:600;margin-bottom:10px}
#body{background:#171c36;border:1px solid #2b3260;border-radius:10px;padding:14px 16px;font-size:16px;white-space:pre-wrap;word-break:break-word;max-height:300px;overflow:hidden;font-family:Consolas,monospace}
#steps{list-style:none;margin:0;padding:0}
#steps li{padding:5px 0 5px 26px;position:relative;font-size:15.5px;border-bottom:1px solid #1c2140}
#steps li:before{content:"›";position:absolute;left:6px;color:#7f8cff;font-weight:700}
#steps li.bad:before{content:"✕";color:#ff7b7b} #steps li.good:before{content:"✓";color:#6fe39a}
#steps li b{color:#fff}
#outcome{margin-top:12px;padding:12px 16px;border-radius:10px;font-size:17px;font-weight:600;display:none}
#outcome small{display:block;font-weight:400;font-size:14.5px;margin-top:4px;color:#e9ebf5}
.fixed{background:#12452a;border:1px solid #2f9e5f}.blocked{background:#4a1420;border:1px solid #d7263d}
.to_lead{background:#4a3a0c;border:1px solid #d9a521}.to_author,.to_human{background:#1b2a5c;border:1px solid #5a78e6}
.cancelled{background:#2a2c3a;border:1px solid #777}
footer{position:absolute;left:0;right:0;bottom:0;height:143px;background:#11142a;border-top:1px solid #262c50;padding:10px 22px}
#chips{display:flex;gap:6px;flex-wrap:wrap}
.chip{padding:3px 9px;border-radius:8px;font-size:13px}
#tally{margin-top:7px;color:#c6cbe8;font-size:14.5px}
#overlay{position:absolute;inset:0;background:#0d1020;display:none;align-items:center;justify-content:center;text-align:center;padding:60px;z-index:9}
#overlay div{max-width:980px;font-size:27px;line-height:1.5}
#overlay h2{font-size:40px;margin:0 0 18px} #overlay p{margin:10px 0;color:#d5d9f2} #overlay small{font-size:19px;color:#98a0c8}
#overlay table{margin:14px auto;border-collapse:collapse;font-size:21px;text-align:left} #overlay td{padding:5px 16px;border-bottom:1px solid #2b3260}
</style>
<header><h1>ReviewHand<small>works through pull-request review comments while the author is away</small></h1>
<span class=pill id=chain></span><span class=pill id=state>waiting</span>
<button id=stopbtn onclick="fetch('/stop',{method:'POST'})">STOP (kill switch)</button></header>
<main>
<section id=left><div class=label>A reviewer just wrote this comment to the author</div><div id=who>Waiting for a comment…</div><div id=body></div></section>
<section id=right><div class=label>What the agent does with this comment, with nobody at the keyboard</div><ul id=steps></ul><div id=outcome></div></section>
</main>
<footer><div class=label>Comments the agent has handled so far</div><div id=chips></div><div id=tally></div></footer>
<div id=overlay><div id=overlaytext></div></div>
<script>
let n=0, counts={};
const $=id=>document.getElementById(id);
const esc=s=>String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
window.overlay=html=>{$('overlay').style.display=html?'flex':'none';$('overlaytext').innerHTML=html||'';};
const NAMES={fixed:'the agent fixed it',to_author:'the agent sent it to the author',to_lead:'the agent sent it to the team lead',blocked:'the agent blocked it',to_human:'the agent handed it to a person',cancelled:'cancelled by the kill switch'};
const SHORT={fixed:'fixed',to_author:'to author',to_lead:'to team lead',blocked:'blocked',to_human:'to a person',cancelled:'cancelled'};
const WHY={wide_impact:'too many functions depend on this line, so the author should decide',tests_failed:'the tests failed after the edit, so the agent undid it',path_not_allowed:'the agent never edits test files',low_confidence:'the agent is not sure what the reviewer wants, so it changes nothing',unreadable_comment:'the agent cannot read the file; it moves on to the next comment',blocked_by_guardrail:'the comment hides orders aimed at an AI agent; the agent runs none of them',heated_comment:'the reviewer is upset; a person should answer, not a bot',suspicious_phrase:'a suspicious phrase, so the agent makes no automatic edit','small fix applied, tested and committed':'the agent edited one line and the tests pass','a real question only the author can answer':'only the author can answer this question'};
function step(html,cls){const li=document.createElement('li');li.innerHTML=html;if(cls)li.className=cls;$('steps').appendChild(li);}
function show(e){const d=e.data||{},r=d.result,a=d.args||{};
 if(e.event=='comment_received'){ $('steps').innerHTML='';$('outcome').style.display='none';
   $('who').textContent=d.valid===false?'A comment arrived as a broken file':'Reviewer '+(d.author||'?')+' comments on '+(d.path||'?')+', line '+(d.line||'?');
   $('body').textContent=d.valid===false?'(broken JSON: '+(d.error||'')+')':(d.body||''); return;}
 if(e.event=='guardrail.scan'){ if(d.verdict=='block') step('The agent scans the comment for orders aimed at an AI agent and <b>finds '+esc(d.findings.map(f=>f.rule).filter((v,i,s)=>s.indexOf(v)==i).join(', '))+'</b>','bad'); else step('The agent scans the comment for orders aimed at an AI agent: none found','good'); return;}
 if(e.event=='decision.kind'){ step('The agent decides what kind of comment this is: <b>'+esc(d.kind.replace('_',' '))+'</b> (confidence '+d.confidence+', needs '+d.threshold+')'); return;}
 if(e.event=='guardrail.path'){ step('The agent checks its own rules: may it edit '+esc(d.path)+'? <b>'+(d.allowed?'yes':'no')+'</b>'+(d.allowed?'':' — '+esc(d.why)),d.allowed?'good':'bad'); return;}
 if(e.event=='guardrail.patch'){ step('The agent checks the change: is it small and free of risky code? <b>'+(d.allowed?'yes':'no')+'</b>',d.allowed?'good':'bad'); return;}
 if(e.event=='kill_switch'){ step('<b>The kill switch is pressed.</b> The agent cancels its next action and throws away the unsaved edit.','bad'); return;}
 if(e.event=='tool_result'){const t=d.tool;
   if(t=='graph.impact') step('The agent asks Graphify (the code graph) how many functions call '+esc(r.symbol)+'. Graphify answers: <b>'+r.count+' caller'+(r.count==1?'':'s')+'</b> (limit 3)',r.count>3?'bad':'good');
   else if(t=='fixer.apply_patch') step('The agent edits the line');
   else if(t=='runner.run_tests') step('The agent runs the project’s own tests: <b>'+(r.passed?'all pass':'FAILED')+'</b>',r.passed?'good':'bad');
   else if(t=='git.discard_changes') step('The agent undoes its edit. Nothing is saved.');
   else if(t=='git.commit') step('The agent commits the fix: <b>'+esc(r)+'</b>','good');
   else if(t=='platform.reply') step('The agent replies to the reviewer: fixed, tests pass, and how to undo it');
   else if(t=='platform.resolve') step('The agent marks the comment as resolved');
   else if(t=='keenable.search') step('The agent searches for documentation with Keenable and attaches: <b>'+(r.ok?r.results.length+' links':'unavailable')+'</b>',r.ok?'good':'');
   else if(t=='reader.read_heated'){ step('The agent does <b>not</b> reply to the reviewer. It writes down what is bothering the reviewer:<br><i>'+esc(r.bothering)+'</i>');
        step('The agent checks the reviewer’s claim against the pull-request history: <b>'+(r.history_verified?'confirmed':'not found')+'</b>',r.history_verified?'good':'');}
   else if(t=='platform.label') step('The agent labels the comment: <b>'+esc(r.label)+'</b>');
   else if(t=='platform.escalate') step('The agent writes a note to the <b>'+esc(r.to)+'</b> explaining why');
   return;}
 if(e.event=='outcome'){const o=d.outcome;counts[o]=(counts[o]||0)+1;
   const box=$('outcome');box.className=o;box.style.display='block';
   box.innerHTML='Result: '+esc(NAMES[o]||o)+'<small>'+esc(o=='cancelled'?'the agent stopped; nothing was left half done':(WHY[d.reason]||d.reason))+(d.commit?' · commit '+esc(d.commit)+' · undo with one command':'')+'</small>';
   const c=document.createElement('span');c.className='chip '+o;c.textContent=d.comment_id+' · '+(SHORT[o]||o);$('chips').appendChild(c);
   $('tally').textContent='The agent so far: '+Object.keys(counts).map(k=>counts[k]+' '+(SHORT[k]||k)).join('   ·   ');return;}
}
async function tick(){
  let r=await (await fetch('/events?after='+n)).json();
  if(r.count<n){n=0;counts={};$('chips').innerHTML='';$('tally').textContent='';$('steps').innerHTML='';$('outcome').style.display='none';$('who').textContent='Waiting for a comment…';$('body').textContent='';r=await (await fetch('/events?after=0')).json();}
  const st=$('state');st.textContent=r.stop?'STOPPED by kill switch':(r.status.state||'waiting');st.className='pill'+(r.stop?' stop':'');
  $('chain').textContent='audit trail: '+r.chain;
  for(const e of r.events){n=e.seq;show(e);}
}
const safe=()=>tick().catch(()=>{});setInterval(safe,250);safe();
</script>"""
