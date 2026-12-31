'use strict';
let studentSelection=null, studentProfilePayload=null, profileRequest=0, searchRequest=0;
const profileScope=item=>({student_id:item.student_id,semester:item.semester,course:item.course});
const sameScope=(a,b)=>a&&b&&a.student_id===b.student_id&&a.semester===b.semester&&a.course===b.course;
function profileConversationTask(context){
 return {id:'student:'+context.semester+':'+context.course+':'+context.student_id,studentId:context.student_id,
   name:context.name,email:context.email,semester:context.semester,course:context.course,
   section:context.sections.join(', '),profileContext:true};
}
async function searchRegisteredStudents(){
 const query=$('studentSearch').value.trim(), request=++searchRequest;
 $('studentSearchStatus').textContent='Searching registered students…';
 $('studentSearchResults').replaceChildren();
 try{
   const response=await fetch('/api/students/search',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({query})});
   const payload=await response.json();
   if(request!==searchRequest)return;
   if(!response.ok)throw Error(payload.error||'Student search failed.');
   const matches=payload.students||[];
   $('studentSearchStatus').textContent=matches.length?(payload.more?'Showing first 50 enrollments; refine your search.':matches.length+' matching enrollment(s).'):'No registered students match this search.';
   $('studentSearchResults').innerHTML=matches.map((s,i)=>'<article class="card task row"><div><strong>'+escape(s.name)+' · '+escape(s.student_id)+'</strong><p class="muted">'+escape(s.semester)+' · '+escape(s.course)+' · '+escape(s.sections.join(', '))+'</p></div><button type="button" data-select-student="'+i+'">Open Student Case</button></article>').join('');
   $('studentSearchResults').onclick=event=>{
     const button=event.target.closest('[data-select-student]');
     if(button&&matches[Number(button.dataset.selectStudent)])openStudentProfile(profileScope(matches[Number(button.dataset.selectStudent)]));
   };
 }catch(error){if(request===searchRequest)$('studentSearchStatus').textContent=error.message}
}
async function openStudentProfile(selection){
 studentSelection=selection;
 const url='/students?'+new URLSearchParams(selection);
 window.history.replaceState(null,'',url);
 return refreshStudentProfile();
}
async function refreshStudentProfile(){
 if(!studentSelection)return;
 const request=++profileRequest, selection={...studentSelection};
 const panel=$('studentProfile'),status=$('studentProfileStatus');
 panel.hidden=true;studentProfilePayload=null;status.textContent='Loading current student records…';
 try{
   const response=await fetch('/api/students/profile',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(selection)});
   const payload=await response.json();
   if(request!==profileRequest)return;
   if(!response.ok)throw Error(payload.error||'Could not load student case.');
   studentProfilePayload=payload;
   preserveSentHistory(payload.tasks);
   tasks=payload.tasks.map(task=>({...task,sent:sent[task.id]?.sent||null}));
   reviewHistory=payload.review_history||[];
   reviewOutcomes=payload.review_outcomes||{};
   renderStudentProfile();
   status.textContent='';
   panel.hidden=false;
 }catch(error){if(request===profileRequest)status.textContent=error.message}
}
function profileTransferForm(context){
 if(context.sections.length!==1||context.available_sections.length<2)return '<p class="muted">A temporary transfer requires one registered section and another section in this course.</p>';
 const targets=context.available_sections.filter(section=>section!==context.sections[0]);
 return '<form id="profileTransferForm" class="card panel block"><h3>Record temporary transfer</h3><div class="profile-form-grid"><label>Registered section<input value="'+escape(context.sections[0])+'" readonly></label><label>Target section<select name="target" required><option value="">Choose section</option>'+targets.map(s=>'<option>'+escape(s)+'</option>').join('')+'</select></label><label>Action<select name="action"><option value="approve">Approve</option><option value="cancel">Cancel approval</option></select></label></div><fieldset><legend>Sessions</legend><div class="session-picks">'+context.session_numbers.map(n=>'<label><input type="checkbox" name="sessions" value="'+escape(n)+'"> '+escape(n)+'</label>').join('')+'</div></fieldset><label>Approval / cancellation reference<textarea name="note" maxlength="1000" required rows="2" placeholder="Email date or reference; no sensitive details."></textarea></label><button class="primary" type="submit">Save Transfer</button><p id="profileTransferStatus" role="status"></p></form>';
}
async function saveProfileTransfer(event){
 event.preventDefault();
 const form=event.currentTarget, button=form.querySelector('button[type=submit]'), status=$('profileTransferStatus');
 if(button.disabled||!studentSelection)return;
 const data=new FormData(form), sessions=data.getAll('sessions').map(Number), selection={...studentSelection};
 if(!sessions.length){status.textContent='Choose at least one session.';return}
 button.disabled=true;status.textContent='Saving transfer…';
 try{
   const response=await fetch('/api/transfers',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...selection,target:data.get('target'),action:data.get('action'),sessions,note:data.get('note')})});
   const payload=await response.json();
   if(!response.ok)throw Error(payload.error||'Transfer could not be saved.');
   if(sameScope(selection,studentSelection)){
     await refreshStudentProfile();
     if(sameScope(selection,studentSelection)&&$('profileTransferStatus'))$('profileTransferStatus').textContent='Transfer saved.';
   }
 }catch(error){status.textContent=error.message}
 finally{button.disabled=false}
}
function studentReviewHistory(groups){
 return groups.length?groups.map(group=>'<details class="session"><summary>Session '+escape(group.case.session)+' · '+(group.status==='resolved'?'Resolved':group.status==='open'?'Open / changed':'No longer active')+'</summary><div class="content">'+group.events.map(e=>'<article class="block"><strong>'+escape(e.action==='resolve'?e.outcome_label:'Reopened')+'</strong><p class="muted">'+escape(e.recorded_at)+'</p><p class="review-note">'+escape(e.note)+'</p></article>').join('')+(group.status==='resolved'?'<button data-action="review" data-id="'+escape(group.task_id)+'">View / Reopen Case</button>':'')+'</div></details>').join(''):'<p class="muted">No review history for this enrollment.</p>';
}
function renderStudentProfile(){
 if(!studentProfilePayload)return;
 const {context:c,enrollments}=studentProfilePayload;
 const panel=$('studentProfile');
 const conversation=profileConversationTask(c);
 const enrollOptions=enrollments.map((item,i)=>'<option value="'+i+'"'+(sameScope(profileScope(item),studentSelection)?' selected':'')+'>'+escape(item.semester)+' · '+escape(item.course)+' · '+escape(item.sections.join(', '))+'</option>').join('');
 const attendance='<div class="table"><table aria-label="Student attendance"><thead><tr><th>Session</th><th>Date</th><th>Registered section</th><th>Attendance</th><th>Transfer status</th></tr></thead><tbody>'+c.attendance.map(a=>'<tr><td>'+escape(a.session)+'</td><td>'+escape(a.date||'—')+'</td><td>'+escape(a.section)+'</td><td class="'+(a.status==='Absent'?'warning':a.status==='Present'?'success':'')+'">'+escape(a.status)+'</td><td>'+escape(a.transfer_status||'—')+(a.target_section?' · '+escape(a.target_section):'')+'</td></tr>').join('')+'</tbody></table></div>';
 const reviews=reviewTasks(), ready=pending();
 const remaining=tasks.filter(t=>!reviews.includes(t)&&!ready.includes(t));
 const approvalHistory=c.transfer_history.length?'<details class="session"><summary>Transfer approval history ('+c.transfer_history.length+')</summary><div class="content">'+c.transfer_history.slice().reverse().map(r=>'<p class="block">'+escape(r.action)+' · Session '+escape(r.session)+' · '+escape(r.home)+' → '+escape(r.target)+' · '+escape(r.recorded_at)+'<br>'+escape(r.note)+'</p>').join('')+'</div></details>':'';
 panel.innerHTML='<div class="card panel profile-heading"><div class="row"><div><h2>'+escape(c.name)+'</h2><p class="muted">'+escape(c.student_id)+' · '+escape(c.email||'No email on roster')+'</p></div><button id="openStudentConversation" class="primary" type="button">Open Conversation ('+threadMessages(conversation).length+')</button></div><label>Course / semester<select id="studentEnrollment">'+enrollOptions+'</select></label><p class="muted">Attendance and correspondence are scoped to the selected enrollment. Email history and sent marks are stored in this browser.</p></div>'+
 '<div class="profile-summary block"><div class="card metric"><span>Recorded absences</span><strong>'+c.absences+'</strong></div><div class="card metric"><span>Needs Review</span><strong>'+reviews.length+'</strong></div><div class="card metric"><span>Ready to Send</span><strong>'+ready.length+'</strong></div><div class="card metric"><span>Waiting transfers</span><strong>'+c.transfers.filter(t=>t.status.startsWith('Waiting')).length+'</strong></div></div>'+
 '<section class="card panel block"><h2>Attendance</h2>'+attendance+'</section>'+
 '<section class="card panel block"><h2>Open Actions</h2>'+(reviews.length||ready.length?'<div class="list">'+[...reviews,...ready].map(t=>taskCard(t,false)).join('')+'</div>':'<p class="muted">No current email or staff-review actions. Check attendance and transfer evidence above.</p>')+
 (remaining.length?'<details class="session"><summary>Other notice / case records ('+remaining.length+')</summary><div class="content list">'+remaining.map(t=>taskCard(t,false)).join('')+'</div></details>':'')+'</section>'+
 '<section class="card panel block"><h2>Temporary Section Transfers</h2>'+transferTable(c.transfers)+profileTransferForm(c)+approvalHistory+'</section>'+
 '<section class="card panel block"><h2>Exception Review History</h2>'+studentReviewHistory(reviewHistory)+'</section>';
 $('studentEnrollment').onchange=event=>{const item=enrollments[Number(event.target.value)];if(item)openStudentProfile(profileScope(item));};
 $('openStudentConversation').onclick=()=>openEmailPreview(conversation,true);
 if($('profileTransferForm'))$('profileTransferForm').onsubmit=saveProfileTransfer;
}
function initStudentCases(){
 $('studentSearchForm').onsubmit=event=>{event.preventDefault();searchRegisteredStudents();};
 const q=new URLSearchParams(window.location.search), selection={student_id:q.get('student_id'),semester:q.get('semester'),course:q.get('course')};
 if(Object.values(selection).every(Boolean)){
   $('studentSearch').value=selection.student_id;
   openStudentProfile(selection);
 }
 window.addEventListener('pageshow',event=>{if(event.persisted&&studentSelection)refreshStudentProfile();});
}
initStudentCases();
