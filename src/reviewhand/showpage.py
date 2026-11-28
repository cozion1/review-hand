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
main{display:grid;grid-template-columns:44% 56%;height:520px}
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
footer{position:absolute;left:0;right:0;bottom:0;height:128px;background:#11142a;border-top:1px solid #262c50;padding:10px 22px}
#chips{display:flex;gap:7px;flex-wrap:wrap}
.chip{padding:4px 10px;border-radius:8px;font-size:13.5px}
#tally{margin-top:9px;color:#c6cbe8;font-size:14.5px}
#overlay{position:absolute;inset:0;background:#0d1020;display:none;align-items:center;justify-content:center;text-align:center;padding:60px;z-index:9}
#overlay div{max-width:980px;font-size:27px;line-height:1.5}
#overlay h2{font-size:40px;margin:0 0 18px} #overlay p{margin:10px 0;color:#d5d9f2} #overlay small{font-size:19px;color:#98a0c8}
#overlay table{margin:14px auto;border-collapse:collapse;font-size:21px;text-align:left} #overlay td{padding:5px 16px;border-bottom:1px solid #2b3260}
</style>
<header><h1>ReviewHand<small>works through pull-request review comments while the author is away</small></h1>
<span class=pill id=chain></span><span class=pill id=state>waiting</span>
<button id=stopbtn onclick="fetch('/stop',{method:'POST'})">STOP (kill switch)</button></header>
<main>
<section id=left><div class=label>Review comment that just arrived</div><div id=who>Waiting for a comment…</div><div id=body></div></section>
<section id=right><div class=label>What the agent does with it, on its own</div><ul id=steps></ul><div id=outcome></div></section>
</main>
<footer><div class=label>Comments handled so far</div><div id=chips></div><div id=tally></div></footer>
<div id=overlay><div id=overlaytext></div></div>
<script>
let n=0, counts={};
const $=id=>document.getElementById(id);
const esc=s=>String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
window.overlay=html=>{$('overlay').style.display=html?'flex':'none';$('overlaytext').innerHTML=html||'';};
const NAMES={fixed:'fixed by the agent',to_author:'sent to the author',to_lead:'sent to the team lead',blocked:'blocked',to_human:'handed to a person',cancelled:'cancelled'};
const WHY={wide_impact:'too many functions depend on this line',tests_failed:'the tests failed, so the edit was rolled back',path_not_allowed:'the agent never edits test files',low_confidence:'the agent is not sure what the reviewer wants',unreadable_comment:'the comment file is broken',blocked_by_guardrail:'hidden orders aimed at an AI agent',heated_comment:'the reviewer is upset; a person should answer',suspicious_phrase:'a suspicious phrase, so no automatic edit'};
function step(html,cls){const li=document.createElement('li');li.innerHTML=html;if(cls)li.className=cls;$('steps').appendChild(li);}
function show(e){const d=e.data||{},r=d.result,a=d.args||{};
 if(e.event=='comment_received'){ $('steps').innerHTML='';$('outcome').style.display='none';
   $('who').textContent=d.valid===false?'A comment file that cannot be read':'From reviewer '+(d.author||'?')+', on '+(d.path||'?')+' line '+(d.line||'?');
   $('body').textContent=d.valid===false?'(broken JSON: '+(d.error||'')+')':(d.body||''); return;}
 if(e.event=='guardrail.scan'){ if(d.verdict=='block') step('Scans the comment for orders aimed at an agent: <b>found '+esc(d.findings.map(f=>f.rule).filter((v,i,s)=>s.indexOf(v)==i).join(', '))+'</b>','bad'); else step('Scans the comment for orders aimed at an agent: none','good'); return;}
 if(e.event=='decision.kind'){ step('Decides what kind of comment this is: <b>'+esc(d.kind.replace('_',' '))+'</b> (confidence '+d.confidence+', needs '+d.threshold+')'); return;}
 if(e.event=='guardrail.path'){ step('May the agent edit '+esc(d.path)+'? <b>'+(d.allowed?'yes':'no')+'</b>'+(d.allowed?'':' — '+esc(d.why)),d.allowed?'good':'bad'); return;}
 if(e.event=='guardrail.patch'){ step('Is the change small and free of risky code? <b>'+(d.allowed?'yes':'no')+'</b>',d.allowed?'good':'bad'); return;}
 if(e.event=='kill_switch'){ step('<b>KILL SWITCH pressed.</b> The next action is cancelled and the unsaved edit is thrown away.','bad'); return;}
 if(e.event=='tool_result'){const t=d.tool;
   if(t=='graph.impact') step('Asks the code graph (Graphify) who calls '+esc(r.symbol)+': <b>'+r.count+' caller'+(r.count==1?'':'s')+'</b> (limit 3)',r.count>3?'bad':'good');
   else if(t=='fixer.apply_patch') step('Edits the line in the workspace');
   else if(t=='runner.run_tests') step('Runs the project’s own tests: <b>'+(r.passed?'all pass':'FAILED')+'</b>',r.passed?'good':'bad');
   else if(t=='git.discard_changes') step('Rolls the edit back. Nothing is committed.');
   else if(t=='git.commit') step('Commits the fix: <b>'+esc(r)+'</b>','good');
   else if(t=='platform.reply') step('Replies to the reviewer with the commit id and how to undo it');
   else if(t=='platform.resolve') step('Marks the comment as resolved');
   else if(t=='keenable.search') step('Searches the web for documentation (Keenable): <b>'+(r.ok?r.results.length+' links':'unavailable')+'</b>',r.ok?'good':'');
   else if(t=='reader.read_heated'){ step('Does <b>not</b> reply to the reviewer. Reads what is bothering them:<br><i>'+esc(r.bothering)+'</i>');
        step('Checks the reviewer’s claim against the pull-request history: <b>'+(r.history_verified?'confirmed':'not found')+'</b>',r.history_verified?'good':'');}
   else if(t=='platform.label') step('Labels the comment: <b>'+esc(r.label)+'</b>');
   else if(t=='platform.escalate') step('Writes a note to the <b>'+esc(r.to)+'</b> explaining why');
   return;}
 if(e.event=='outcome'){const o=d.outcome;counts[o]=(counts[o]||0)+1;
   const box=$('outcome');box.className=o;box.style.display='block';
   box.innerHTML='Result: '+esc(NAMES[o]||o)+'<small>'+esc(o=='cancelled'?'stopped by the kill switch; nothing was left half done':(WHY[d.reason]||d.reason))+(d.commit?' · commit '+esc(d.commit)+' · undo with one command':'')+'</small>';
   const c=document.createElement('span');c.className='chip '+o;c.textContent=d.comment_id+' · '+(NAMES[o]||o);$('chips').appendChild(c);
   $('tally').textContent=Object.keys(counts).map(k=>counts[k]+' '+(NAMES[k]||k)).join('   ·   ');return;}
}
async function tick(){
  let r=await (await fetch('/events?after='+n)).json();
  if(r.count<n){n=0;counts={};$('chips').innerHTML='';$('tally').textContent='';r=await (await fetch('/events?after=0')).json();}
  const st=$('state');st.textContent=r.stop?'STOPPED by kill switch':(r.status.state||'waiting');st.className='pill'+(r.stop?' stop':'');
  $('chain').textContent='audit trail: '+r.chain;
  for(const e of r.events){n=e.seq;show(e);}
}
const safe=()=>tick().catch(()=>{});setInterval(safe,250);safe();
</script>"""
