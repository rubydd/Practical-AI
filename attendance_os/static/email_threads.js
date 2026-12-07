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
   semester:historySemester(task),section:task.section,session:task.session,date:task.date};
}

function recordThreadMail(task,message){
 const key=studentThreadKey(task);
 const thread=studentThreads[key]||={student:threadStudent(task),messages:[]};
 const last=thread.messages.at(-1);
 if(last?.direction===message.direction&&last.subject===message.subject&&last.text===message.text)return saveStudentThreads();
 thread.messages.push({...message,date:today(),time:Date.now()});
 const saved=saveStudentThreads();
 renderEmailHistory();
 renderEmailMetrics();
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
   '<details'+(openLatest&&index===messages.length-1?' open':'')+'><summary>'+ (message.direction==='outgoing'?'Office sent':'Student replied')+
   ' · '+escape(message.date)+(message.subject?' · '+escape(message.subject):'')+'</summary><div class="content">'+
   (message.text?'<pre>'+escape(message.text)+'</pre>':'<p class="muted">The original body was not recorded.</p>')+'</div></details>'
 ).join('')+'</div>':'<p class="muted">No messages recorded for this student yet.</p>';
 if(openLatest){
   const history=log.closest('details');
   history.open=true;
   log.querySelector('details[open] > summary')?.focus();
 }
}

function openEmailPreview(task, expandThread=false){
 const ready=validRecipient(task.email);
 const draft=hasDraft(task);
 const to=ready?escape(task.email):'Verify recipient email in the master roster';
 const notice=draft?'<p><strong>To</strong> '+to+'</p><p><strong>Subject</strong> '+escape(task.policy.subject)+
   '</p><pre>'+escape(task.policy.body)+'</pre>'+
   (ready&&!task.sent?'<div class="actions"><a class="download" href="'+
   escape(mailto(task.email,task.policy.subject,task.policy.body))+'">Open in Mail App</a></div>':''):
   '<p>'+escape(task.policy?.review_reason||'The original notice body is unavailable.')+'</p>';
 const title=(task.name||'Student')+' · '+(draft?'Email Preview':'Email Conversation');
 const undo=task.sent&&!task.archived?'<button data-action="undo" data-id="'+escape(task.id)+'">Undo Sent Status</button>':'';
 openDialog(title,notice+undo+
   '<section class="block mail-thread" aria-label="AI-Assisted Response"><h3>AI-Assisted Response</h3>'+
   '<details '+(expandThread?'open':'')+'><summary>Conversation History</summary><div class="content" data-thread-log></div></details>'+
   '<form class="block" data-thread-reply><label>Paste the student’s reply<textarea name="reply" rows="4" maxlength="5000" required></textarea></label>'+
   '<div class="actions"><button type="submit" class="primary">Generate Reply</button></div></form>'+
   '<p data-thread-status role="status" aria-live="polite"></p><div data-thread-result></div>'+
   '<details class="block"><summary>Record an Email You Sent</summary><div class="content">'+
   '<form data-thread-log-sent><label>Subject<input name="subject" maxlength="250" required></label>'+
   '<label>Email body<textarea name="body" rows="4" maxlength="5000" required></textarea></label>'+
   '<div class="actions"><button type="submit">Save Sent Email</button></div></form></div></details></section>');
 const panel=$('dialogBody').querySelector('.mail-thread');
 displayThread(task,panel);
 panel.querySelector('[data-thread-reply]').onsubmit=event=>generateThreadReply(event,task,panel);
 panel.querySelector('[data-thread-log-sent]').onsubmit=event=>{
   event.preventDefault();
   const {subject,body}=event.currentTarget.elements;
   if(!subject.value.trim()||!body.value.trim())return;
   const saved=recordThreadMail(task,{direction:'outgoing',subject:subject.value.trim(),text:body.value.trim()});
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
       history:history.filter(item=>item.text).slice(-12).map(item=>({direction:item.direction,text:item.text.slice(0,5000)})),
       student:{student_id:task.studentId,course:task.course,semester:historySemester(task)},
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
 const result=panel.querySelector('[data-thread-result]');
 if(!answer.subject||!answer.body){
   const list=items=>'<ul>'+items.map(item=>'<li>'+escape(item)+'</li>').join('')+'</ul>';
   result.innerHTML='<div class="card panel"><h4>Write This Reply Manually</h4><p>'+escape(answer.summary)+'</p>'+
     list(answer.recommended_actions||[])+(answer.writing_guide?.length?
       '<h4>How to structure your reply</h4>'+list(answer.writing_guide):'')+'</div>';
   return;
 }
 const previous=threadMessages(task).filter(item=>item.direction==='outgoing'&&item.subject).at(-1);
 const subject=previous?( /^re:/i.test(previous.subject)?previous.subject:'Re: '+previous.subject ):answer.subject;
 const contact=validRecipient(task.email);
 result.innerHTML='<div class="card panel"><h4>Suggested Reply</h4><label>Subject<input data-reply-subject value="'+
   escape(subject)+'" maxlength="250"></label><label>Email body<textarea data-reply-body rows="8" maxlength="5000">'+
   escape(answer.body)+'</textarea></label><div class="actions"><button data-reply-action="subject">Copy Subject</button>'+
   '<button data-reply-action="body">Copy Email Body</button>'+
   (contact?'<button data-reply-action="open">Open in Mail App</button>':'')+
   '<button data-reply-action="sent">Mark Reply as Sent</button></div>'+
   (answer.model_notice?'<p class="muted">'+escape(answer.model_notice)+'</p>':
     answer.model_used?'<p class="muted">LLM assisted</p>':'')+'</div>';
 result.onclick=event=>{
   const button=event.target.closest('[data-reply-action]');
   if(!button)return;
   const subject=result.querySelector('[data-reply-subject]').value.trim();
   const body=result.querySelector('[data-reply-body]').value.trim();
   if(button.dataset.replyAction==='subject'){copy(subject);return}
   if(button.dataset.replyAction==='body'){copy(body);return}
   if(!subject||!body)return;
   if(button.dataset.replyAction==='open'){window.location.href=mailto(task.email,subject,body);return}
   const saved=recordThreadMail(task,{direction:'outgoing',subject,text:body});
   result.onclick=null;
   result.replaceChildren();
   displayThread(task,panel,true);
   panel.querySelector('[data-thread-status]').textContent=saved?'Reply recorded as sent.':'Reply is recorded for this tab only.';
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
