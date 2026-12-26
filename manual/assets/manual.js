/* Mako manual: theme toggle, client-side search (works offline / file://), TOC highlight, image zoom. */
(function(){
  var root=document.documentElement;
  var tb=document.getElementById('theme');
  if(tb)tb.onclick=function(){var t=root.dataset.theme==='dark'?'light':'dark';root.dataset.theme=t;try{localStorage.setItem('mako-theme',t)}catch(e){}};
  // search
  var q=document.getElementById('q'),box=document.getElementById('results'),IDX=window.MAKO_INDEX||[],sel=0,hits=[];
  function norm(s){return (s||'').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'')}
  IDX.forEach(function(e){e._t=norm(e.t);e._x=norm(e.x);e._i=e.t.split(/[\s+\-–·()]+/).filter(Boolean).map(function(w){return w[0].toLowerCase()}).join('')});
  function score(e,terms,raw){var s=0;
    if(e._t===raw)s+=100; if(e._t.indexOf(raw)===0)s+=40; if(raw.length>1&&e._i===raw.replace(/\s/g,''))return 90+(e.k&&e.k.indexOf('tool')===0?4:0);
    for(var i=0;i<terms.length;i++){var t=terms[i],ti=e._t.indexOf(t),xi=e._x.indexOf(t);
      if(ti<0&&xi<0)return 0; if(ti>=0)s+=ti===0?20:12; if(xi>=0)s+=3;}
    if(e.k&&e.k.indexOf('tool')===0)s+=4; return s;}
  function esc(s){return s.replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}
  function snippet(e,terms){var x=e.x||'',i=norm(x).indexOf(terms[0]||'');if(i<0)i=0;var a=Math.max(0,i-40);return (a?'…':'')+x.substr(a,140)}
  function run(){var raw=norm(q.value.trim());if(!raw){box.hidden=true;return}
    var terms=raw.split(/\s+/);hits=IDX.map(function(e){return [score(e,terms,raw),e]}).filter(function(h){return h[0]>0})
      .sort(function(a,b){return b[0]-a[0]}).map(function(h){return h[1]}).filter(function(e,i,arr){return arr.findIndex(function(o){return o.t===e.t&&o.u.split('#')[0]===e.u.split('#')[0]})===i}).slice(0,12);sel=0;
    box.innerHTML=hits.length?hits.map(function(e,i){return '<a href="'+e.u+'" class="'+(i===0?'on':'')+'" role="option"><small>'+esc(e.k==='page'?'Page':e.k)+'</small><b>'+esc(e.t)+'</b><em>'+esc(snippet(e,terms))+'</em></a>'}).join(''):'<div class="none">Nothing found. Try a tool name (“bevel”), initials (“qd”) or a key (“alt+space”).</div>';
    box.hidden=false}
  function mv(d){var as=box.querySelectorAll('a');if(!as.length)return;as[sel].className='';sel=(sel+d+as.length)%as.length;as[sel].className='on';as[sel].scrollIntoView({block:'nearest'})}
  if(q){q.addEventListener('input',run);q.addEventListener('keydown',function(ev){
      if(ev.key==='ArrowDown'){mv(1);ev.preventDefault()}else if(ev.key==='ArrowUp'){mv(-1);ev.preventDefault()}
      else if(ev.key==='Enter'){var a=box.querySelectorAll('a')[sel];if(a)location.href=a.getAttribute('href')}
      else if(ev.key==='Escape'){q.value='';box.hidden=true;q.blur()}});
    document.addEventListener('keydown',function(ev){if((ev.key==='/'||(ev.key==='k'&&(ev.ctrlKey||ev.metaKey)))&&document.activeElement!==q){q.focus();q.select();ev.preventDefault()}});
    document.addEventListener('click',function(ev){if(!ev.target.closest('.search'))box.hidden=true});}
  // TOC highlight
  var links=[].slice.call(document.querySelectorAll('.toc a'));
  if(links.length&&'IntersectionObserver' in window){var map={};links.forEach(function(a){map[a.getAttribute('href').slice(1)]=a});
    var io=new IntersectionObserver(function(es){es.forEach(function(e){if(e.isIntersecting){links.forEach(function(a){a.classList.remove('on')});var a=map[e.target.id];if(a)a.classList.add('on')}})},{rootMargin:'-80px 0px -70% 0px'});
    Object.keys(map).forEach(function(id){var el=document.getElementById(id);if(el)io.observe(el)})}
  // zoom
  var lb=document.getElementById('lb');
  document.addEventListener('click',function(ev){var z=ev.target.closest('a.zoom');if(z&&lb){ev.preventDefault();lb.querySelector('img').src=z.getAttribute('href');lb.hidden=false}
    else if(ev.target.closest('.lb')){lb.hidden=true}});
  document.addEventListener('keydown',function(ev){if(ev.key==='Escape'&&lb)lb.hidden=true});
})();
