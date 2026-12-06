(() => {
  const config=window.DECK_VIEWER,$=id=>document.getElementById(id),holders=[],near=new Set();let exporting=false;
  if(config.pdfExport===false)$('viewer-export').hidden=true;
  $('deck-title').textContent=config.kind==='Backs'?'Card backs':'Your deck';$('sheet-count').textContent=`${config.sheet_count} ${config.sheet_count===1?'sheet':'sheets'} · Letter paper`;$('sheet-total').textContent=`/ ${config.sheet_count}`;$('jump-sheet').max=config.sheet_count;
  function scale(){const value=$('viewer-zoom').value==='1'?1:Math.min(1,(document.documentElement.clientWidth-28)/856);document.documentElement.style.setProperty('--sheet-width',(856*value)+'px');document.documentElement.style.setProperty('--sheet-height',(1096*value)+'px');document.documentElement.style.setProperty('--sheet-scale',value);document.documentElement.style.setProperty('--toolbar-space',(document.querySelector('.viewer-toolbar').offsetHeight+12)+'px');}
  function sync(){
    const center=innerHeight/2;
    const wanted=[...near].sort((a,b)=>Math.abs(holders[a].getBoundingClientRect().top-center)-Math.abs(holders[b].getBoundingClientRect().top-center)).slice(0,4);
    holders.forEach((holder,index)=>{
      const surface=holder.querySelector('.sheet-surface'),existing=surface.querySelector('iframe');
      if(!wanted.includes(index)&&existing){existing.remove();surface.classList.remove('loaded');}
    });
    // One sheet loads at a time, the one most on screen first, then the nearest: each fits its cards with the whole
    // device to itself, so the sheet being read shows sooner (four at once made it wait for the others). The next
    // starts when the last is shown (reveal).
    const bar=document.querySelector('.viewer-toolbar').getBoundingClientRect().bottom;
    const onScreen=index=>{const r=holders[index].getBoundingClientRect();return Math.max(0,Math.min(r.bottom,innerHeight)-Math.max(r.top,bar));};
    const surfaceOf=index=>holders[index].querySelector('.sheet-surface');
    const loading=wanted.some(index=>surfaceOf(index).querySelector('iframe')&&!surfaceOf(index).classList.contains('loaded'));
    const next=wanted.filter(index=>!surfaceOf(index).querySelector('iframe')).sort((a,b)=>onScreen(b)-onScreen(a)||wanted.indexOf(a)-wanted.indexOf(b))[0];
    if(!loading&&next!==undefined){
      const surface=surfaceOf(next),frame=document.createElement('iframe'),file=config.files[next];
      frame.className='sheet-frame';frame.title=`Sheet ${next+1}`;frame.tabIndex=-1;surface.append(frame);
      // A sheet fitted before (the workbench fits the first ones as soon as the deck is made) is shown from the store at
      // once; any other loads, fits its cards, and is kept for next time.
      SheetCache.get(file,config.deck).then(fitted=>{
        if(!frame.isConnected)return;
        const loaded=handler=>frame.addEventListener('load',()=>{if(frame.contentDocument&&frame.contentDocument.URL!=='about:blank')handler();});
        if(fitted){loaded(()=>showFitted(frame,surface));frame.srcdoc=fitted;}
        else{loaded(()=>reveal(frame,surface,file));frame.src=file;}
      });
    }
    // The sheet that fills most of the screen below the toolbar.
    const top=document.querySelector('.viewer-toolbar').getBoundingClientRect().bottom,seen=index=>{const r=holders[index].getBoundingClientRect();return Math.min(r.bottom,innerHeight)-Math.max(r.top,top);};
    const visible=wanted.filter(index=>seen(index)>0).sort((a,b)=>seen(b)-seen(a))[0];
    if(visible!==undefined&&document.activeElement!==$('jump-sheet'))$('jump-sheet').value=visible+1;
    // Where the reader is: that sheet, and how far into it the toolbar's edge has come (kept through a resize).
    if(visible!==undefined){const r=holders[visible].getBoundingClientRect();place={sheet:visible,into:Math.max(0,Math.min(1,(top-r.top)/r.height))};}
  }
  let place=null;
  // A sheet is shown once its cards are fitted: its script marks <html data-fitted> when done (before, the text showed at
  // full size for a moment, then snapped to its size). A sheet written before it said so is shown as soon as it loads.
  function showSheet(surface){if(!surface.classList.contains('loaded')){surface.classList.add('loaded');sync();}}
  // A sheet from the store is fitted already: it is shown once its fonts are in.
  async function showFitted(frame,surface){try{await frame.contentDocument.fonts.ready;}catch(e){}showSheet(surface);}
  function reveal(frame,surface,file){
    const show=()=>showSheet(surface);let root=null;
    try{const doc=frame.contentDocument;root=doc&&[...doc.scripts].some(s=>s.textContent.includes('dataset.fitted'))?doc.documentElement:null;}catch(e){}
    if(!root||root.dataset.fitted){if(root)keep();show();return;}
    function keep(){try{SheetCache.put(file,config.deck,SheetCache.capture(frame));}catch(e){}}
    const watch=new MutationObserver(()=>{if(root.dataset.fitted){watch.disconnect();keep();show();}});
    watch.observe(root,{attributes:true,attributeFilter:['data-fitted']});
    setTimeout(()=>{watch.disconnect();show();},15000);           // never left hidden
  }
  // A turned phone or a resized window lays the sheets out at a new size: the reader stays at the same place.
  function keepPlace(){
    const held=place;scale();measure();
    if(held){const holder=holders[held.sheet],top=document.querySelector('.viewer-toolbar').getBoundingClientRect().bottom,r=holder.getBoundingClientRect();
      window.scrollTo(0,scrollY+r.top-top+held.into*r.height);}
    sync();
  }
  const observer=new IntersectionObserver(entries=>{entries.forEach(entry=>{const i=Number(entry.target.dataset.sheet);entry.isIntersecting?near.add(i):near.delete(i);});sync();},{rootMargin:'90% 0px'});
  // Only the sheets around the reader have a placeholder; the rest of the deck is two spacers of the same height, so
  // every sheet keeps its place on the page and the scroll bar spans the whole deck. Making a placeholder for each of
  // a big deck's ~2,000 sheets before anything else held the first sheet back by over a second on a slow phone.
  // pitch: one placeholder's height and the 28px between two.
  const total=config.files.length,SPAN=5,before=document.createElement('div'),after=document.createElement('div');let lo=0,hi=0,pitch=0;
  $('sheets').append(before,after);
  function make(index){
    const holder=document.createElement('section');holder.className='sheet-placeholder';holder.dataset.sheet=index;holder.setAttribute('aria-label',`Sheet ${index+1}`);holder.id=`sheet-${index+1}`;
    const label=document.createElement('div');label.className='sheet-label';label.textContent=`SHEET ${index+1}`;
    const surface=document.createElement('div');surface.className='sheet-surface';holder.append(label,surface);return holder;
  }
  function spacers(){before.style.height=(lo*pitch)+'px';after.style.height=((total-hi)*pitch)+'px';}
  function windowAt(first,last){
    first=Math.max(0,Math.min(first,total-1));last=Math.max(first+1,Math.min(total,last));
    for(let i=lo;i<hi;i++)if((i<first||i>=last)&&holders[i]){observer.unobserve(holders[i]);near.delete(i);holders[i].remove();delete holders[i];}
    let anchor=after;
    for(let i=last-1;i>=first;i--){if(holders[i])anchor=holders[i];else{const holder=make(i);holders[i]=holder;anchor.before(holder);observer.observe(holder);anchor=holder;}}
    lo=first;hi=last;if(pitch)spacers();
  }
  function measure(){const any=holders[lo];pitch=any.getBoundingClientRect().height+28;spacers();}
  // Every scroll to a sheet (a jump, a #sheet-N link, a search match) makes its placeholder first.
  function go(index){if(index<lo+1||index>=hi-1)windowAt(index-SPAN,index+SPAN+1);holders[index].scrollIntoView({block:'start'});}
  // Scrolling moves the placeholders with the reader, before the edge of them comes into reach.
  let ticking=false;
  window.addEventListener('scroll',()=>{if(ticking)return;ticking=true;requestAnimationFrame(()=>{ticking=false;
    const top=$('sheets').getBoundingClientRect().top,centre=Math.max(0,Math.min(total-1,Math.floor((innerHeight/2-top-18)/pitch)));
    if(centre-lo<3&&lo>0||hi-centre<4&&hi<total)windowAt(centre-SPAN,centre+SPAN+1);});},{passive:true});
  windowAt(0,2*SPAN+1);
  // A link to #sheet-N (the workbench's category rows) opens at that sheet.
  function opening(){const match=/^#sheet-(\d+)$/.exec(location.hash);if(match&&total)go(Math.max(1,Math.min(total,Number(match[1])))-1);}
  window.addEventListener('hashchange',opening);
  // Find cards by anything they say (the app's server looks through the deck's text, /deck-search): every
  // match in deck order, the current one framed on its sheet and the words marked on it.
  let matches=[],words=[],current=-1,mark=null,lit=null,searchTimer=0,shown=0,searched='';
  if(config.search)$('viewer-find').hidden=false;
  function clearMark(){if(mark){mark.remove();mark=null;}try{lit?.CSS?.highlights?.delete('deck-find');}catch(e){}lit=null;}
  function counter(){$('find-count').textContent=!$('find-card').value.trim()?'':matches.length?`${current+1} / ${matches.length}`:'No match';$('find-prev').disabled=$('find-next').disabled=matches.length<1;}
  function frameOf(sheet){const frame=holders[sheet]&&holders[sheet].querySelector('.sheet-surface.loaded iframe');return frame&&frame.contentDocument&&frame.contentDocument.readyState==='complete'?frame:null;}
  function markWords(frame,slot){
    // The searched words on the card (and on the copies that colour a card of several rarities), without changing its text.
    const view=frame.contentWindow,doc=frame.contentDocument;if(!view.CSS?.highlights||!view.Highlight)return;
    if(!doc.getElementById('deck-find-style')){const style=doc.createElement('style');style.id='deck-find-style';style.textContent='::highlight(deck-find){background-color:#ffd54a;color:#111}';doc.head.append(style);}
    const ranges=[],walker=doc.createTreeWalker(slot,NodeFilter.SHOW_TEXT);
    for(let node=walker.nextNode();node;node=walker.nextNode()){
      const text=node.nodeValue.toLowerCase();
      for(const word of words)for(let at=text.indexOf(word);at>=0;at=text.indexOf(word,at+word.length)){const range=doc.createRange();range.setStart(node,at);range.setEnd(node,at+word.length);ranges.push(range);}
    }
    view.CSS.highlights.set('deck-find',new view.Highlight(...ranges));lit=view;
  }
  function frameMatch(index,tries){
    if(index!==current)return;
    const match=matches[index],frame=frameOf(match[0]);
    if(!frame){if(tries<100)setTimeout(()=>frameMatch(index,tries+1),100);return;}
    const card=frame.contentDocument.querySelectorAll('.card:not(.stripe-copy)')[match[1]];if(!card)return;
    const r=card.getBoundingClientRect(),surface=holders[match[0]].querySelector('.sheet-surface');clearMark();
    mark=document.createElement('div');mark.className='find-mark';
    Object.assign(mark.style,{left:r.left/8.56+'%',top:r.top/10.96+'%',width:r.width/8.56+'%',height:r.height/10.96+'%'});
    surface.append(mark);try{markWords(frame,card.parentElement);}catch(e){}mark.scrollIntoView({block:'center'});
  }
  function show(index){
    if(!matches.length)return;current=(index+matches.length)%matches.length;counter();clearMark();
    go(matches[current][0]);setTimeout(()=>frameMatch(current,0),50);
  }
  async function search(){
    const query=$('find-card').value.trim().toLowerCase(),ask=++shown;
    if(!query){matches=[];current=-1;searched='';clearMark();counter();return;}
    $('find-count').textContent='Searching…';
    let found=[];
    try{const response=await fetch('/deck-search?kind='+encodeURIComponent(config.kind)+'&q='+encodeURIComponent(query));if(response.ok)found=(await response.json()).matches||[];}catch(e){}
    if(ask!==shown)return;
    searched=query;words=query.split(/\s+/).filter(Boolean);matches=found;current=-1;if(matches.length)show(0);else{clearMark();counter();}
  }
  $('find-card').addEventListener('focus',()=>fetch('/deck-search?kind='+encodeURIComponent(config.kind)+'&q=').catch(()=>{}),{once:true});
  $('find-card').addEventListener('input',()=>{clearTimeout(searchTimer);searchTimer=setTimeout(search,350);});
  $('find-card').addEventListener('keydown',event=>{if(event.key!=='Enter')return;event.preventDefault();clearTimeout(searchTimer);
    if(matches.length&&$('find-card').value.trim().toLowerCase()===searched)show(current+(event.shiftKey?-1:1));else search();});
  $('find-prev').addEventListener('click',()=>show(current-1));$('find-next').addEventListener('click',()=>show(current+1));
  $('jump-sheet').addEventListener('change',()=>{const value=Math.max(1,Math.min(config.sheet_count,Number($('jump-sheet').value)||1));$('jump-sheet').value=value;go(value-1);});
  $('viewer-zoom').addEventListener('change',()=>{scale();measure();sync();});window.addEventListener('resize',keepPlace);scale();measure();opening();
  $('viewer-export').addEventListener('click',async()=>{
    if(exporting)return;exporting=true;$('viewer-export').disabled=true;$('viewer-status').textContent='Preparing your complete PDF…';
    try{
      const response=await fetch('/export-pdf',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kind:config.kind})});const job=await response.json();if(!response.ok)throw new Error(job.error||'Export could not start.');
      if(config.platform==='android'&&window.AndroidUI?.beginExport)window.AndroidUI.beginExport(job.id);
      let result;
      do{await new Promise(r=>setTimeout(r,800));const status=await fetch('/export-status?id='+encodeURIComponent(job.id));result=await status.json();if(!status.ok||result.state==='failed')throw new Error(result.error||'Export could not finish.');$('viewer-status').textContent=`Creating PDF: ${result.completed_sheets||0} / ${result.total_sheets||'?'} pages`;}while(result.state!=='complete');
      $('viewer-status').textContent='Your complete PDF is ready.';const link=document.createElement('a');link.textContent='Save PDF';link.href=result.download;link.download=result.download.split('/').pop();
      if(config.platform==='android'&&window.AndroidUI?.savePdf)link.addEventListener('click',e=>{e.preventDefault();window.AndroidUI.savePdf(link.download);});
      $('viewer-status').append(link);
      if(config.platform==='android')for(const [label,action] of [['Share','sharePdf'],['Print','printPdf']])if(window.AndroidUI?.[action]){
        const button=document.createElement('button');button.textContent=label;button.className='quiet';button.addEventListener('click',()=>window.AndroidUI[action](link.download));$('viewer-status').append(' ',button);
      }
    }catch(error){$('viewer-status').textContent=error.message;}finally{exporting=false;$('viewer-export').disabled=false;}
  });
})();
