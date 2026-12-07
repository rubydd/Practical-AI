'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const escape = value => String(value ?? '').replace(/[&<>"']/g, char => ({
    '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
  })[char]);
  const list = items => '<ul>' + items.map(item => '<li>' + escape(item) + '</li>').join('') + '</ul>';
  const turns = [];
  let busy = false;

  function renderAnswer(answer, index) {
    const draft = answer.editable_reply || answer;
    if (draft.subject && draft.body) {
      return '<article class="assistant-message"><h3>Suggested Reply</h3><p><strong>' + escape(draft.subject) +
        '</strong></p><pre>' + escape(draft.body) + '</pre><div class="actions">' +
        '<button data-copy="subject" data-turn="' + index + '">Copy Subject</button>' +
        '<button data-copy="body" data-turn="' + index + '">Copy Email Body</button></div>' +
        (answer.manual_review ? '<p class="warning">Staff review required before sending.</p>' : '') +
        (answer.model_notice ? '<p class="muted">' + escape(answer.model_notice) + '</p>' : '') + '</article>';
    }
    return '<article class="assistant-message"><h3>Write This Reply Manually</h3><p>' +
      escape(answer.summary) + '</p>' + list(answer.recommended_actions || []) +
      (answer.writing_guide?.length ? '<h4>How to structure your reply</h4>' + list(answer.writing_guide) : '') +
      '</article>';
  }

  function render() {
    $('chatLog').innerHTML = turns.map((turn, index) =>
      '<article class="assistant-message user"><strong>' +
      (turn.kind === 'email' ? 'Student Reply' : 'Your Follow-up') +
      '</strong><p>' + escape(turn.text) + '</p></article>' +
      (turn.answer ? renderAnswer(turn.answer, index) : '')).join('');
    const initial = !turns.length;
    $('newReply').hidden = initial;
    $('newReply').disabled = busy;
    $('generateReply').disabled = busy;
    $('assistantMessage').placeholder = initial ? 'Paste the student’s reply here' : 'Ask for a revision or add more context';
    $('assistantMessage').labels[0].textContent = initial ? 'Student email reply' : 'Follow-up';
    $('generateReply').textContent = initial ? 'Generate Reply' : 'Send';
  }

  $('assistantComposer').onsubmit = async event => {
    event.preventDefault();
    const input = $('assistantMessage');
    const text = input.value.trim();
    if (!text || busy) return;
    const turn = {kind:turns.length ? 'question' : 'email', text};
    turns.push(turn);
    input.value = '';
    busy = true;
    render();
    $('chatStatus').textContent = 'Checking the attendance policy…';
    try {
      const history = turns.length <= 10 ? turns : [turns[0], ...turns.slice(-9)];
      const response = await fetch('/api/assistant/reply', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({messages:history.map(({kind,text}) => ({kind,text}))})
      });
      const payload = await response.json();
      if (!response.ok) throw Error(payload.error || 'Could not prepare a reply.');
      turn.answer = payload.answer;
      $('chatStatus').textContent = '';
    } catch (error) {
      turns.pop();
      input.value = text;
      $('chatStatus').textContent = error.message;
    } finally {
      busy = false;
      render();
    }
  };

  $('newReply').onclick = () => {
    if (busy) return;
    turns.length = 0;
    $('assistantMessage').value = '';
    $('chatStatus').textContent = '';
    render();
    $('assistantMessage').focus();
  };

  $('chatLog').onclick = async event => {
    const button = event.target.closest('[data-copy]');
    if (!button) return;
    const answer = turns[Number(button.dataset.turn)]?.answer;
    const text = (answer?.editable_reply || answer)?.[button.dataset.copy];
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      $('chatStatus').textContent = 'Copied.';
    } catch {
      const input = document.createElement('textarea');
      input.value = text;
      $('chatLog').append(input);
      input.select();
      let copied = false;
      try {copied = document.execCommand('copy')} catch { /* Clipboard is optional. */ }
      input.remove();
      $('chatStatus').textContent = copied ? 'Copied.' : 'Select and copy the text from the draft.';
    }
  };
})();
