'use strict';

let policyInventory;
const policyField = (name,label,value='',size=1200) =>
  '<label>'+escape(label)+'<textarea name="'+escape(name)+'" rows="2" maxlength="'+size+'">'+escape(value)+'</textarea></label>';

function sourceDetails(items){
 return items.map(item=>'<details><summary>'+escape(item.section)+' <small>'+escape(item.locator)+
   '</small></summary><div class="content"><pre>'+escape(item.excerpt)+'</pre></div></details>').join('');
}

function sourceCard(meta){
 if(!meta)return '<p class="muted">Source file unavailable.</p>';
 return '<div class="row"><div><strong>'+escape(meta.title)+'</strong><p>'+escape(meta.approval_status)+
   ' · '+(meta.version?'Version '+escape(meta.version):'Version not supplied')+'</p></div>'+
   '<a class="download" href="/api/policy/documents/'+encodeURIComponent(meta.id)+'">Download Original Word Document</a></div>'+
   (meta.effective_note?'<p class="muted">'+escape(meta.effective_note)+'</p>':'');
}

async function policyRequest(url, method, payload){
 const response=await fetch(url,{method,headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});
 const data=await response.json();
 if(!response.ok)throw Error(data.error||'The request could not be completed.');
 return data;
}

async function loadPolicyCenter(){
 $('policyStatus').textContent='Loading policy sources…';
 try{
   policyInventory=await policyRequest('/api/policy','GET');
   const {documents,official,operational,cases,semesters,categories}=policyInventory;
   $('officialPolicies').innerHTML=sourceCard(documents.find(item=>item.level===1))+sourceDetails(official);
   $('operationalPolicies').innerHTML=sourceCard(documents.find(item=>item.level===2))+sourceDetails(operational);
   if ($('policyCases')) {
   $('policyCases').innerHTML=cases.length?cases.map(entry=>
     '<details><summary>'+escape(entry.scenario)+' <small>'+escape(entry.semester)+' · '+escape(entry.course)+
     ' · '+escape(entry.review_status==='archived'?'Archived':entry.reusable?'Reusable staff example':'Historical case')+
     '</small></summary><div class="content"><p>'+escape(categories[entry.category]||entry.category)+
     ' · Level 3 · '+entry.reuse_count+' recorded draft reuses</p><p>'+escape(entry.gap||'No gap description provided.')+
     '</p><p><strong>Official references</strong> '+escape(entry.official_references.join(', ')||'None recorded')+
     '</p><p><strong>Proposed rules</strong> '+escape(entry.operational_rule_ids.join(', ')||'None recorded')+'</p>'+
     '<p><strong>Suggested clarification</strong> '+escape(entry.suggested_clarification||'None recorded')+'</p>'+
     (entry.reply?'<pre>'+escape(entry.reply)+'</pre>':'')+
     (entry.review_status==='archived'?'':'<div class="actions"><button data-case-edit="'+escape(entry.id)+
     '">Edit Case</button><button data-case-archive="'+escape(entry.id)+'">Archive Case</button></div>')+
     '</div></details>').join(''):'<p class="muted">No cases have been saved yet.</p>';
   const semesterSelect=$('reviewSemester'), selected=semesterSelect.value;
   semesterSelect.replaceChildren(...semesters.map(semester=>new Option(semester,semester)));
   if(semesters.includes(selected))semesterSelect.value=selected;
   }
   $('policyStatus').textContent='';
 }catch(error){$('policyStatus').textContent=error.message}
}

function editPolicyCase(entry){
 openDialog('Edit Case Record','<form id="policyCaseEdit" class="policy-form">'+
   policyField('inquiry','Anonymized inquiry',entry.inquiry,5000)+policyField('scenario','Generalized scenario',entry.scenario)+
   policyField('student_request','Student request',entry.student_request,1000)+policyField('circumstances','Relevant circumstances',entry.circumstances,1500)+
   policyField('reply','Human response',entry.reply,4000)+policyField('administrative_decision','Recorded administrative decision',entry.administrative_decision)+
   policyField('learned_knowledge','Reusable handling',entry.learned_knowledge,1500)+policyField('limitations','Conditions and limitations',entry.limitations,1500)+
   policyField('gap','Policy gap',entry.gap,1500)+policyField('suggested_clarification','Suggested clarification',entry.suggested_clarification,1500)+
   policyField('reasoning','Staff reasoning',entry.reasoning,1500)+
   '<label><input type="checkbox" name="reusable" '+(entry.reusable?'checked':'')+'> Allow staff reuse</label>'+
   '<label><input type="checkbox" name="confirm" required> I confirm this anonymized update.</label>'+
   '<button type="submit" class="primary">Save Changes</button><p id="caseEditStatus" role="status"></p></form>');
 const form=$('policyCaseEdit');
 form.onsubmit=async event=>{
   event.preventDefault();
   const button=form.querySelector('button[type=submit]');
   button.disabled=true;
   try{
     const fields=Object.fromEntries(new FormData(form));
     await policyRequest('/api/policy/cases/'+encodeURIComponent(entry.id),'PATCH',
       {...fields,approved:form.elements.confirm.checked,reusable:form.elements.reusable.checked});
     $('preview').close();
     await loadPolicyCenter();
   }catch(error){$('caseEditStatus').textContent=error.message}
   finally{button.disabled=false}
 };
}

if ($('policyCases')) $('policyCases').onclick=async event=>{
 const button=event.target.closest('[data-case-edit],[data-case-archive]');
 if(!button)return;
 const entry=policyInventory.cases.find(item=>item.id===(button.dataset.caseEdit||button.dataset.caseArchive));
 if(!entry)return;
 if(button.dataset.caseEdit){editPolicyCase(entry);return}
 if(!window.confirm('Archive this case and remove it from active retrieval?'))return;
 try{
   await policyRequest('/api/policy/cases/'+encodeURIComponent(entry.id),'PATCH',{approved:true,archive:true});
   await loadPolicyCenter();
 }catch(error){$('policyStatus').textContent=error.message}
};

if ($('semesterReview')) $('semesterReview').onsubmit=async event=>{
 event.preventDefault();
 const button=event.currentTarget.querySelector('button');
 button.disabled=true;$('reviewStatus').textContent='Comparing sources and saved cases…';
 $('reviewDownload').replaceChildren();
 try{
   const result=await policyRequest('/api/policy/reviews','POST',{semester:$('reviewSemester').value});
   $('reviewDownload').innerHTML='<a class="download" href="'+escape(result.download_url)+'">Download Draft Word Report</a>';
   $('reviewStatus').textContent='Draft — For Program Office Review and Approval';
 }catch(error){$('reviewStatus').textContent=error.message}
 finally{button.disabled=false}
};
loadPolicyCenter();
