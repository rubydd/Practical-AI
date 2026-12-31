'use strict';

const threadStorageKey = 'hkust-attendance-os-student-threads-v1';
const studentThreadKey = task => JSON.stringify([historySemester(task),task.course,task.studentId]);
let studentThreads = {};
try { studentThreads = JSON.parse(localStorage.getItem(threadStorageKey) || '{}') || {} }
catch { /* The history starts empty if storage is unavailable. */ }

function saveStudentThreads(){
 try{localStorage.setItem(threadStorageKey,JSON.stringify(studentThreads));return true}
 catch{feedback('Browser storage is unavailable. This email history is available until the page closes.');return false}
}

function threadStudent(task){
 return {id:task.id,studentId:task.studentId,name:task.name,email:task.email,course:task.course,
   semester:historySemester(task),section:task.section,session:task.session,date:task.date,profileContext:task.profileContext};
}

function recordThreadMail(task,message){
 const key=studentThreadKey(task);
 const thread=studentThreads[key]||={student:threadStudent(task),messages:[]};
 const last=thread.messages.at(-1);
 const index=message.draftId?thread.messages.findIndex(entry=>entry.draftId===message.draftId&&entry.direction==='draft'):-1;
 if(index<0&&last?.direction===message.direction&&last.subject===message.subject&&last.text===message.text)return saveStudentThreads();
 const entry={...message,date:today(),time:Date.now()};
 if(index>=0)thread.messages[index]=entry;
 else thread.messages.push(entry);
 const saved=saveStudentThreads();
 renderEmailHistory();
 renderEmailMetrics();
 if(typeof renderStudentProfile==='function'&&document.querySelector("main")?.dataset.page==="students")renderStudentProfile();
 return saved;
}

function threadMessages(task){
 const key=studentThreadKey(task);
 const notices=completed().filter(item=>studentThreadKey(item)===key).map(item=>({
   direction:'outgoing',subject:item.policy?.subject||'Attendance notice',
   text:item.policy?.body||'',date:item.sent,time:Date.parse(item.sent),notice:true,
 }));
 return [...notices,...(studentThreads[key]?.messages||[])].sort((a,b)=>a.time-b.time);
}

function recordedSentCount(){
 return completed().length+Object.values(studentThreads).reduce((count,thread)=>
   count+thread.messages.filter(message=>message.direction==='outgoing').length,0);
}

function historyGroups(){
 const groups=new Map();
 for(const [key,thread] of Object.entries(studentThreads)){
   groups.set(key,thread.student);
 }
 for(const notice of completed().reverse()){
   groups.set(studentThreadKey(notice),notice);
 }
 return [...groups].map(([key,task])=>({key,task}))
   .sort((a,b)=>(a.task.name||'').localeCompare(b.task.name||''));
}

function renderEmailHistory(){
 const history=$('studentEmailHistory');
 const groups=historyGroups();
 const students=new Set(groups.map(({task})=>task.studentId)).size;
 $('historyLabel').textContent='Student Email History ('+students+' student'+(students===1?'':'s')+')';
 if(!history.open)return;
 const words=$('historySearch').value.trim().toLowerCase().split(/\s+/);
 const matches=groups.filter(({task})=>words.every(word=>
   [task.name,task.studentId,task.course,historySemester(task)].join(' ').toLowerCase().includes(word)));
 $('historyEntries').innerHTML=matches.length?matches.map(({key,task})=>
   '<article class="card task row"><div><strong>'+escape(task.name||'Student')+'</strong><div class="muted">'+
   escape(task.studentId)+' · '+escape(task.course)+' · '+escape(historySemester(task))+
   '</div></div><button type="button" data-history-key="'+escape(key)+'">Open Conversation</button></article>'
 ).join(''):'<p class="muted">'+(groups.length?'No students match this search.':'No recorded email conversations yet.')+'</p>';
 renderHistoryActions(groups.map(group=>group.task));
}

function clearThreadSemester(semester){
 for(const [key,thread] of Object.entries(studentThreads)){
   if(historySemester(thread.student)===semester)delete studentThreads[key];
 }
 return saveStudentThreads();
}

function mailto(to,subject,body){
 return 'mailto:'+encodeURIComponent(to).replace('%40','@')+'?subject='+encodeURIComponent(subject)+'&body='+encodeURIComponent(body);
}

function displayThread(task, panel, openLatest=false){
 const messages=threadMessages(task);
 const log=panel.querySelector('[data-thread-log]');
 log.innerHTML=messages.length?'<div class="list">'+messages.map((message,index)=>
   '<details'+(openLatest&&index===messages.length-1?' open':'')+'><summary>'+
   (message.direction==='outgoing'?'Office sent':message.direction==='draft'?'Reply saved':'Student replied')+
   ' · '+escape(message.date)+(message.subject?' · '+escape(message.subject):'')+'</summary><div class="content">'+
   (message.text?'<pre>'+escape(message.text)+'</pre>':'<p class="muted">The original body was not recorded.</p>')+
   (message.direction==='draft'?'<button type="button" data-reopen-draft="'+index+'">Edit Saved Reply</button>':'')+'</div></details>'
 ).join('')+'</div>':'<p class="muted">No messages recorded for this student yet.</p>';
 log.onclick=event=>{
   const button=event.target.closest('[data-reopen-draft]');
   const item=button&&messages[Number(button.dataset.reopenDraft)];
   if(item?.direction!=='draft')return;
   renderThreadDraft(task,panel,{subject:item.subject,body:item.text,draftId:item.draftId});
 };
 if(openLatest){
   const history=log.closest('details');
   history.open=true;
   log.querySelector('details[open] > summary')?.focus();
 }
}

function noticeEvidence(task){
 const references=task.policy?.policy_references;
 if(!Array.isArray(references)||!references.length)return '';
 return '<details class="block"><summary>Policy evidence ('+references.length+')</summary><div class="content">'+
  references.map(ref=>'<article class="block"><strong>'+escape(ref.section||ref.document||'Policy')+'</strong><p class="muted">'+escape(ref.document||'')+' · '+escape(ref.locator||'')+'</p><pre>'+escape(ref.excerpt||'')+'</pre></article>').join('')+
  '</div></details>';
}
function openEmailPreview(task, expandThread=false){
 const ready=validRecipient(task.email);
 const draft=hasDraft(task);
 const to=ready?escape(task.email):'Recipient not available — enter manually in Outlook';
 const notice=draft?'<p><strong>To</strong> '+to+'</p><p><strong>Subject</strong> '+escape(task.policy.subject)+
   '</p><pre>'+escape(task.policy.body)+'</pre>'+
   (!task.sent?'<div class="actions">'+(ready?'<a class="download primary" href="'+
   escape(mailto(task.email,task.policy.subject,task.policy.body))+'">Open in Mail App</a>':'')+
   (ready?'<button type="button" data-action="to" data-id="'+escape(task.id)+'">Copy Recipient</button>':'')+
   '<button type="button" data-action="subject" data-id="'+escape(task.id)+'">Copy Subject</button>'+
   '<button type="button" data-action="body" data-id="'+escape(task.id)+'">Copy Email Body</button>'+
   '<button type="button" data-action="sent" data-id="'+escape(task.id)+'">Mark as Sent</button></div>'+
   '<p class="muted">Send the message in your mail app before marking it as sent.</p>':''):
   '<p>'+escape(task.profileContext?'Open a conversation for this registered student. No attendance notice is selected.':task.policy?.review_reason||'The original notice body is unavailable.')+'</p>';
 const title=(task.name||'Student')+' · '+(task.profileContext?'Student Conversation':draft?'Email Preview':'Staff Review / Conversation');
 const undo=task.sent&&!task.archived&&!task.review?'<button data-action="undo" data-id="'+escape(task.id)+'">Undo Sent Status</button>':'';
 openDialog(title,'<p class="muted">'+escape(task.semester||'')+' · '+escape(task.course||'')+' · '+escape(task.section||'')+(task.session?' · Session '+escape(task.session):'')+'</p>'+notice+undo+noticeEvidence(task)+reviewControls(task)+
   '<section class="block mail-thread" aria-label="AI-Assisted Response"><h3>AI-Assisted Response</h3>'+
   '<details '+(expandThread?'open':'')+'><summary>Conversation History</summary><div class="content" data-thread-log></div></details>'+
   '<form class="block" data-thread-reply><label>Paste the student’s reply<textarea name="reply" rows="4" maxlength="5000" required></textarea></label>'+
   '<div class="actions"><button type="submit" class="primary">Generate Reply</button></div></form>'+
   '<p data-thread-status role="status" aria-live="polite"></p><div data-thread-result></div>'+
   (continuousLearningEnabled()?'<div data-guidance-panel></div>':'')+
   '<details class="block"><summary>Record an Email You Sent</summary><div class="content">'+
   '<form data-thread-log-sent><label>Subject<input name="subject" maxlength="250" required></label>'+
   '<label>Email body<textarea name="body" rows="4" maxlength="5000" required></textarea></label>'+
   '<div class="actions"><button type="submit">Save Sent Email</button></div></form></div></details></section>');
 bindReviewControls(task);
 const panel=$('dialogBody').querySelector('.mail-thread[aria-label="AI-Assisted Response"]');
 displayThread(task,panel);
 panel.querySelector('[data-thread-reply]').onsubmit=event=>generateThreadReply(event,task,panel);
 panel.querySelector('[data-thread-log-sent]').onsubmit=event=>{
   event.preventDefault();
   const {subject,body}=event.currentTarget.elements;
   if(!subject.value.trim()||!body.value.trim())return;
   const sentBody=body.value.trim();
   const saved=recordThreadMail(task,{direction:'outgoing',subject:subject.value.trim(),text:sentBody});
   promptKnowledgeUpdate(task,panel,sentBody);
   event.currentTarget.reset();
   displayThread(task,panel,true);
   panel.querySelector('[data-thread-status]').textContent=saved?'Sent email recorded.':'Sent email is recorded for this tab only.';
 };
}

async function generateThreadReply(event,task,panel){
 event.preventDefault();
 const form=event.currentTarget, input=form.elements.reply, text=input.value.trim();
 const button=form.querySelector('button');
 if(!text||button.disabled)return;
 const status=panel.querySelector('[data-thread-status]'), result=panel.querySelector('[data-thread-result]');
 const history=threadMessages(task);
 const last=history.at(-1);
 if(last?.direction==='incoming'&&last.text===text)history.pop();
 recordThreadMail(task,{direction:'incoming',subject:'',text});
 displayThread(task,panel);
 button.disabled=true;
 status.textContent='Checking the policy and this student’s conversation…';
 result.replaceChildren();
 try{
   const response=await fetch('/api/assistant/reply',{
     method:'POST',headers:{'Content-Type':'application/json'},
     body:JSON.stringify({
       messages:[{kind:'email',text}],
       history:history.filter(item=>item.direction!=='draft'&&(item.text||item.subject)).slice(-12).map(item=>({
         direction:item.direction,text:[item.subject,item.text].filter(Boolean).join('\n').slice(0,5000),
       })),
       student:{student_id:task.studentId,course:task.course,semester:historySemester(task)},
       notice_id:task.id,
     }),
   });
   const payload=await response.json();
   if(!response.ok)throw Error(payload.error||'Could not generate a reply.');
   status.textContent='';
   input.value='';
   displayThreadAnswer(task,panel,payload.answer);
 }catch(error){status.textContent=error.message}
 finally{button.disabled=false}
}

function displayThreadAnswer(task,panel,answer){
 const reply=answer.editable_reply||answer.provisional_reply||
   (answer.body?{subject:answer.subject,body:answer.body}:null);
 if(!reply?.body){
   panel.querySelector('[data-thread-status]').textContent='No draft was returned. Restart Attendance OS from the updated project and try again.';
   return;
 }
 renderThreadDraft(task,panel,{...answer,...reply});
}

function continuousLearningEnabled(){
 return document.querySelector("main")?.dataset.continuousLearning === "1";
}

function promptKnowledgeUpdate(task,panel,reply,scenario='',analysis){
 if(!continuousLearningEnabled())return;
 const target=panel.querySelector('[data-guidance-panel]');
 if(!target)return;
 target.innerHTML='<div class="card panel"><h4>Update Reusable Guidance?</h4>'+
   '<p>Keep this as an individual email record, or review an anonymized version for similar cases.</p>'+
   '<div class="actions"><button type="button" data-update-knowledge>Review for Reuse</button>'+
   '<button type="button" data-keep-email>Keep Email Only</button></div></div>';
 target.querySelector('[data-update-knowledge]').onclick=()=>offerGuidanceSave(task,panel,reply,scenario,analysis);
 target.querySelector('[data-keep-email]').onclick=()=>target.replaceChildren();
}

const caseFields = [
 ['inquiry','Anonymized inquiry',5000],['scenario','Generalized scenario',1200],
 ['student_request','Student request',1000],['circumstances','Relevant circumstances',1500],
 ['reply','Human response',4000],['administrative_decision','Recorded administrative decision (if any)',1200],
 ['learned_knowledge','Reusable handling',1500],['limitations','Conditions and limitations',1500],
 ['gap','Policy gap',1500],['suggested_clarification','Suggested policy clarification',1500],['reasoning','Staff reasoning (optional)',1500],
];

function knowledgeField(name,label,limit,value=''){
 return '<label>'+escape(label)+'<textarea name="'+escape(name)+'" rows="2" maxlength="'+limit+'">'+escape(value)+'</textarea></label>';
}

async function postKnowledge(route,payload){
 const response=await fetch('/api/policy/'+route,{
   method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),
 });
 const data=await response.json();
 if(!response.ok)throw Error(data.error||'Could not complete this request.');
 return data;
}

function offerGuidanceSave(task,panel,reply,scenario='',analysis={}){
 const target=panel.querySelector('[data-guidance-panel]');
 if(!target)return;
 let reusable=reply;
 for(const privateValue of [task.name,task.email,task.studentId].filter(Boolean)){
   reusable=reusable.replaceAll(privateValue,'[Student]');
 }
 target.innerHTML='<details class="block" open><summary>Provide Human Response or Save a Policy Gap</summary><div class="content">'+
   '<form data-extract-knowledge class="policy-form">'+
   knowledgeField('inquiry','Anonymized inquiry',5000)+knowledgeField('scenario','Generalized scenario',1200,scenario)+
   knowledgeField('reply','Human response',4000,reusable.slice(0,4000))+
   knowledgeField('reasoning','Staff reasoning (optional)',1500)+
   '<label class="guidance-confirm"><input type="checkbox" name="reusable"> Make it available for staff reuse</label>'+
   '<label class="guidance-confirm"><input type="checkbox" name="anonymized" required> I removed names, IDs, contact details, and exact dates.</label>'+
   '<div class="actions"><button type="submit">Extract Knowledge</button></div></form>'+
   '<p data-guidance-status role="status"></p><div data-knowledge-review></div></div></details>';
 const student={student_id:task.studentId,course:task.course,semester:historySemester(task)};
 const status=target.querySelector('[data-guidance-status]');
 const form=target.querySelector('[data-extract-knowledge]');
 form.onsubmit=async event=>{
   event.preventDefault();
   const button=form.querySelector('button');
   const output=target.querySelector('[data-knowledge-review]');
   if(button.disabled)return;
   button.disabled=true;status.textContent='Extracting a draft entry…';output.replaceChildren();
   try{
     const fields=Object.fromEntries(new FormData(form));
     const payload=await postKnowledge('extract',{...fields,student,category:analysis?.category,
       gap:analysis?.gap_summary||'',reusable:form.elements.reusable.checked,anonymized:form.elements.anonymized.checked});
     status.textContent='';
     renderKnowledgeReview(output,payload.entry,student,status,form);
   }catch(error){status.textContent=error.message}
   finally{button.disabled=false}
 };
}

function renderKnowledgeReview(output,entry,student,status,initialForm){
 output.innerHTML='<form data-confirm-knowledge class="policy-form"><h4>Review Knowledge Entry</h4>'+
   '<p class="muted">Level 3. Staff experience remains separate from official policy.</p>'+
   (entry.model_notice?'<p class="muted">'+escape(entry.model_notice)+'</p>':'')+
   (entry.reuse_assessment?'<p>'+escape(entry.reuse_assessment)+'</p>':'')+
   caseFields.map(([name,label,limit])=>knowledgeField(name,label,limit,entry[name]||'')).join('')+
   '<p><strong>Official references</strong> '+escape((entry.official_references||[]).join(', ')||'None')+
   '</p><p><strong>Proposed operational rules</strong> '+escape((entry.operational_rule_ids||[]).join(', ')||'None')+'</p>'+
   '<label class="guidance-confirm"><input type="checkbox" name="reusable" '+(entry.reusable?'checked':'')+
   '> Make it available for staff reuse</label>'+
   '<label class="guidance-confirm"><input type="checkbox" name="approved" required> I reviewed and confirm this anonymized entry.</label>'+
   '<div class="actions"><button type="submit" class="primary">Confirm &amp; Save Knowledge</button></div></form>';
 const form=output.querySelector('form');
 form.onsubmit=async event=>{
   event.preventDefault();
   const button=form.querySelector('button');
   if(button.disabled)return;
   button.disabled=true;status.textContent='Saving the confirmed entry…';
   try{
     const fields=Object.fromEntries(new FormData(form));
     const result=await postKnowledge('cases',{...fields,student,category:entry.category,
       reusable:form.elements.reusable.checked,approved:form.elements.approved.checked});
     status.textContent=result.updated_existing?'Case updated.':'Case saved to the Policy Center.';
     initialForm.hidden=true;form.hidden=true;
   }catch(error){status.textContent=error.message}
   finally{button.disabled=false}
 };
}

function renderThreadDraft(task,panel,answer,scenario){
 const result=panel.querySelector('[data-thread-result]');
 const previous=threadMessages(task).filter(item=>item.direction==='outgoing'&&item.subject).at(-1);
 const subject=!answer.draftId&&previous?(/^re:/i.test(previous.subject)?previous.subject:'Re: '+previous.subject):answer.subject;
 const contact=validRecipient(task.email);
 result.innerHTML='<div class="card panel"><h4>'+(answer.draftId?'Saved Reply':'Suggested Reply')+'</h4>'+
   '<label>Subject<input data-reply-subject value="'+escape(subject)+'" maxlength="250"></label>'+
   '<label>Email body<textarea data-reply-body rows="8" maxlength="5000">'+escape(answer.body)+'</textarea></label>'+
   '<div class="actions"><button data-reply-action="subject">Copy Subject</button>'+
   '<button data-reply-action="body">Copy Email Body</button>'+
   (contact?'<button data-reply-action="open">Open in Mail App</button>':'')+
   '<button data-reply-action="save" class="primary">Save Edited Reply</button>'+
   '<button data-reply-action="sent">Mark Reply as Sent</button></div>'+
   ((answer.manual_review||answer.draft_sources?.requires_staff_review)?
     '<p class="warning">Staff review required before sending.</p>':'')+
   (answer.model_notice?'<p class="muted">'+escape(answer.model_notice)+'</p>':
     answer.model_used?'<p class="muted">LLM assisted</p>':'')+'</div>'+
   (continuousLearningEnabled()&&answer.staff_guidance?.length?'<details class="block"><summary>Saved Staff Guidance</summary><div class="content">'+
     answer.staff_guidance.map((item,index)=>'<article class="block"><strong>'+escape(item.scenario)+'</strong><pre>'+
       escape(item.reply)+'</pre>'+
       (item.requires_conflict_review?'<p class="warning">Program confirmation is required before reuse.</p>':
        '<p class="muted">Historical reference only. Reusable procedures may inform the suggested reply; prior decisions are not copied.</p>')+'</article>').join('')+'</div></details>':'');
 result.onclick=async event=>{
   const button=event.target.closest('[data-reply-action]');
   if(!button)return;
   const subject=result.querySelector('[data-reply-subject]').value.trim();
   const body=result.querySelector('[data-reply-body]').value.trim();
   if(button.dataset.replyAction==='subject'){copy(subject);return}
   if(button.dataset.replyAction==='body'){copy(body);return}
   if(!subject||!body)return;
   if(button.dataset.replyAction==='open'){window.location.href=mailto(task.email,subject,body);return}
   const wasSent=button.dataset.replyAction==='sent';
   const draftId=answer.draftId||(wasSent?undefined:'draft-'+Date.now()+'-'+Math.random().toString(36).slice(2));
   const saved=recordThreadMail(task,{direction:wasSent?'outgoing':'draft',draftId,subject,text:body});
   result.onclick=null;
   result.replaceChildren();
   displayThread(task,panel,true);
   panel.querySelector('[data-thread-status]').textContent=saved?
     (wasSent?'Reply recorded as sent.':'Edited reply saved without marking it sent.'):'Reply is recorded for this tab only.';
   promptKnowledgeUpdate(task,panel,body,scenario,answer.policy_analysis);
 };
}

function initEmailHistory(){
 const history=$('studentEmailHistory');
 history.addEventListener('toggle',renderEmailHistory);
 $('historySearch').addEventListener('input',renderEmailHistory);
 $('historyEntries').onclick=event=>{
   const button=event.target.closest('[data-history-key]');
   if(!button)return;
   const group=historyGroups().find(item=>item.key===button.dataset.historyKey);
   if(group)openEmailPreview(group.task,true);
 };
 renderEmailHistory();
}
