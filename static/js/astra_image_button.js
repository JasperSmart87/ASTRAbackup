/* ASTRA_WEB_IMAGE_BUTTON (Wren, 21 Oct 2026): Jasper's image button in her browser chat.
   Inert unless GET /api/image_status answers ok (switch on). Then: an IMAGE button beside SEND opens a small
   row (description box, MAKE button, status line). Status arrives as 'image_request' events over the page's
   existing /stream (index.html hands them to window.AstraImageButton.update). A finished image is shown as
   a tool bubble in the chat with its saved path. Nothing here writes to her record. */
(function(){
  'use strict';
  var MAX=600, current='', row=null, box=null, go=null, line=null;
  var LABEL={queued:'Queued',waiting:'Waiting for her to finish a turn',making:'Making an image',
             done:'Done',refused:'Not made',failed:'Failed'};
  function el(tag,cls,text){var e=document.createElement(tag); if(cls) e.className=cls; if(text!=null) e.textContent=text; return e;}
  function setLine(state,text){
    if(!line) return;
    line.textContent=(LABEL[state]||state||'')+(text&&state!=='done'?(': '+text):'');
    line.setAttribute('data-state',state||'');
  }
  function busy(on){ if(go) go.disabled=!!on; if(box) box.disabled=!!on; }
  function bubble(data){
    var chat=document.getElementById('chat-box'); if(!chat) return null;
    var div=el('div','msg system astra-image-msg');
    var inner=el('div','msg-inner');
    inner.appendChild(el('strong',null,'IMAGE // '));
    inner.appendChild(document.createTextNode(String(data.prompt||'')));
    if(data.url && /^\/api\/image_file\/[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(data.url)){
      var a=el('a'); a.href=data.url; a.target='_blank'; a.rel='noopener';
      var img=el('img','astra-image'); img.src=data.url; img.alt=String(data.prompt||'image');
      a.appendChild(img); inner.appendChild(el('br')); inner.appendChild(a);
    }
    var meta=el('div','msg-meta',String(data.path||''));
    div.appendChild(inner); div.appendChild(meta);
    var thinking=document.getElementById('thinking-indicator');
    if(thinking&&thinking.parentNode===chat) chat.insertBefore(div,thinking); else chat.appendChild(div);
    chat.scrollTop=chat.scrollHeight;
    return div;
  }
  function update(data){
    if(!data||typeof data!=='object') return;
    if(current && data.id && data.id!==current) return;
    setLine(data.state,data.text||'');
    if(data.state==='done'){ bubble(data); }
    if(data.state==='done'||data.state==='refused'||data.state==='failed'){ busy(false); current=''; }
    else busy(true);
  }
  function send(){
    var p=(box.value||'').trim();
    if(!p){ setLine('refused','the description is empty'); return; }
    if(p.length>MAX){ setLine('refused','the description is '+p.length+' characters; the limit is '+MAX); return; }
    busy(true); setLine('queued','');
    return fetch('/api/image_request',{method:'POST',headers:{'Content-Type':'application/json'},
                                       body:JSON.stringify({prompt:p})})
      .then(function(r){ return r.json().then(function(j){ return {status:r.status, j:j}; }); })
      .then(function(res){
        if(res.status===202&&res.j&&res.j.ok){ current=res.j.id||''; box.value=''; }
        else { setLine('refused',(res.j&&res.j.error)||('HTTP '+res.status)); busy(false); }
      })
      .catch(function(e){ setLine('failed',String(e)); busy(false); });
  }
  function mount(){
    var area=document.querySelector('.input-area'); if(!area||row) return;
    var style=el('style');
    style.textContent='.astra-image-row{display:none;gap:8px;align-items:center;padding:6px 0;max-width:1000px;width:100%;margin:0 auto}'+
      '.astra-image-row.open{display:flex}.astra-image-row textarea{flex:1;min-height:38px;resize:vertical}'+
      '.astra-image-status{font-size:12px;opacity:.8;min-width:160px}.astra-image{max-width:min(512px,100%);border-radius:6px;margin-top:6px;display:block}';
    document.head.appendChild(style);
    var toggle=el('button','astra-image-toggle','IMAGE'); toggle.type='button'; toggle.id='image-btn';
    toggle.title='Ask her for an image (goes straight through)';
    row=el('div','astra-image-row'); row.id='image-row';
    box=el('textarea'); box.id='image-prompt'; box.maxLength=MAX; box.placeholder='Describe the image (up to '+MAX+' characters)';
    go=el('button',null,'MAKE'); go.type='button'; go.id='image-send';
    line=el('span','astra-image-status',''); line.id='image-status';
    row.appendChild(box); row.appendChild(go); row.appendChild(line);
    toggle.addEventListener('click',function(){ row.classList.toggle('open'); if(row.classList.contains('open')) box.focus(); });
    go.addEventListener('click',send);
    var sendBtn=document.getElementById('send-btn');
    if(window.AstraImageButton.steady&&sendBtn&&sendBtn.parentNode===area){
      // ASTRA_WATCH_BTN_STEADY: IMAGE sits beside SEND and looks like the row's other small buttons
      toggle.className+=' astra-image-steady';
      style.textContent+='.astra-image-toggle.astra-image-steady{background:transparent;border:1px solid var(--border);color:var(--text-dim);'+
        'border-radius:8px;padding:0 12px;font-size:10px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;cursor:pointer;flex-shrink:0}';
      area.insertBefore(toggle,sendBtn.nextSibling);
    } else {
      area.appendChild(toggle);
    }
    area.parentNode.insertBefore(row,area);
    window.AstraImageButton.mounted=true;
  }
  window.AstraImageButton={update:update, send:send, mount:mount, mounted:false, steady:false};
  function probe(){
    // ASTRA_WATCH_BTN_STEADY is read from the server (GET /api/ui_flags; 404 = off = the old placement)
    var flags=fetch('/api/ui_flags').then(function(r){ return r.ok?r.json():null; }).catch(function(){ return null; });
    fetch('/api/image_status').then(function(r){ return r.ok?r.json():null; })
      .then(function(j){ return flags.then(function(f){ return {j:j, f:f}; }); })
      .then(function(x){ var j=x.j;
        window.AstraImageButton.steady=!!(x.f&&x.f.ok&&x.f.watch_btn_steady);
        if(j&&j.ok&&j.on){ mount(); if(j.busy){ busy(true); setLine('making',''); } } })
      .catch(function(){});
  }
  if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',probe); else probe();
})();
