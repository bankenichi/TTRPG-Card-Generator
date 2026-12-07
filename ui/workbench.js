(() => {
  'use strict';
  const config = window.WORKBENCH;
  const catalog = config.datasets;
  const names = Object.keys(catalog);
  const $ = id => document.getElementById(id);
  const defaults = {background:'parchment-background.svg',watermark:'watermark-emblem.svg',cardBack:'card-back.svg',emblem:'watermark-emblem.svg'};
  // [key, title, bundled choices, upload hint]. The back's emblem is chosen from the watermark emblems.
  const assetKinds = [['background','Background',config.assets.backgrounds,'Portrait SVG or PNG artwork.'],['watermark','Watermark',config.assets.watermarks,'Transparent SVG or PNG emblem.'],
    ['cardBack','Card back',config.assets.cardBacks,'Portrait SVG or PNG artwork, under the emblem.'],['emblem','Back emblem',config.assets.watermarks,'Transparent SVG or PNG emblem for the back.']];
  const transparentAssets = new Set(['watermark','emblem']);
  const storageKey = 'ttrpg.workbench.v1';
  const labels = {'0':'Cantrips',A:'Abjuration',C:'Conjuration',D:'Divination',E:'Enchantment',I:'Illusion',N:'Necromancy',T:'Transmutation',V:'Evocation',str:'Strength',dex:'Dexterity',con:'Constitution',int:'Intelligence',wis:'Wisdom',cha:'Charisma',EI:'Eldritch Invocations',AI:'Artificer Infusions',AS:'Arcane Shots',ED:'Elemental Disciplines','FS:F':'Fighting Styles',RN:'Rune Knight Runes',PB:'Pact Boons','MV:B':'Battle Master Maneuvers',MM:'Metamagic',RP:'Renown Perks',none:'None / Other',yes:'Required',no:'Not required'};
  const icons = {Actions:'action-triangle-glyph',Backgrounds:'backgrounds',Bastions:'bastions',Bestiary:'bestiary',Classes:'classes','Conditions / Diseases':'conditions-diseases',Decks:'decks',Deities:'deities',Feats:'feats',Items:'items',Languages:'languages','Optional Features':'optionalfeatures',Psionics:'psionics',Races:'races',Skills:'skills',Spells:'spells',Vehicles:'vehicles'};
  const filterNames = {playtest:'Source material',cr:'Challenge rating',reqAttune:'Attunement',attunement:'Attunement',featureType:'Feature type',name:'Class'};
  const pretty = text => String(text).replace(/\.svg$/i,'').replace(/[-_]/g,' ').replace(/\b\w/g,c=>c.toUpperCase());
  // Letter where it is the usual paper (the Americas' Letter countries), A4 everywhere else; the user can change it.
  const papers=['Letter','A4'];
  const localPaper=(()=>{try{const region=(new Intl.Locale(navigator.language).maximize().region||'');
    return ['US','CA','MX','PH','CL','CO','VE','GT','CR','PA','DO','PR','SV','NI','HN'].includes(region)?'Letter':'A4';}catch(_){return 'Letter';}})();
  const state = {selected:[],filters:{},assets:{...defaults},active:catalog.Items?'Items':names[0],paper:localPaper};
  const uploads = {};
  let generating = false, exporting = false, pdfResult = null;
  // The deck request the last generated deck was made from: while the selection still matches it, the
  // sticky panel offers that deck (Open deck, Export PDF) instead of generating it again.
  let generatedSignature = null, activityTimer = 0;
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey)||'null');
    if (saved) {
      state.selected = (saved.selected||[]).filter(name=>name in catalog);
      state.active = names.includes(saved.active)?saved.active:state.active;
      if (papers.includes(saved.paper)) state.paper = saved.paper;
      for (const name of names) {
        state.filters[name] = {};
        for (const [key, values] of Object.entries(catalog[name].filters||{})) {
          state.filters[name][key] = (saved.filters?.[name]?.[key]||[]).filter(value=>values.includes(value));
        }
      }
      for (const [key,,options] of assetKinds) {
        const value=saved.assets?.[key];
        if ((options||[]).includes(value)||value==='Default'||(key==='emblem'&&value==='None'))state.assets[key]=value;
      }
    }
  } catch (_) { /* An unavailable/corrupt local preference must not block the app. */ }
  function persist() {
    try { localStorage.setItem(storageKey,JSON.stringify(state)); } catch (_) {}
  }
  // The deck by category: cards, sheets and a link to its first sheet; its groups (rarity, creature type,
  // spell level or type) open under it. Every card type is kept, folded away, below.
  function renderCategories(result){
    const list=$('result-categories'),types=Object.entries(result.type_counts||{}).sort((a,b)=>b[1]-a[1]);list.replaceChildren();
    for(const category of result.categories||[]){
      const row=element('div','category-result'),details=element('details'),summary=element('summary');
      const last=category.first_sheet+category.sheets-1;
      summary.append(element('strong','',category.name),element('span','',`${category.cards.toLocaleString()} ${category.cards===1?'card':'cards'}`),
        element('span','',category.sheets===1?`Sheet ${category.first_sheet}`:`Sheets ${category.first_sheet}–${last}`));
      details.append(summary);
      const groups=element('ul','category-groups'),most=Math.max(1,...category.groups.map(g=>g[1]));
      for(const [name,count] of category.groups){
        const item=element('li'),bar=element('span','bar'),fill=element('i');fill.style.width=`${Math.max(2,100*count/most)}%`;bar.append(fill);
        item.append(element('span','',name),bar,element('b','',count.toLocaleString()));groups.append(item);
      }
      if(category.groups.length>1)details.append(groups);else{summary.classList.add('single');summary.addEventListener('click',event=>event.preventDefault());}
      const open=element('a','category-open','Open ›');open.href=`${result.preview}#sheet-${category.first_sheet}`;open.target='_blank';open.rel='noopener';
      open.setAttribute('aria-label',`Open ${category.name} at sheet ${category.first_sheet}`);
      row.append(details,open);list.append(row);
    }
    $('result-types').replaceChildren(...types.map(([name,count])=>element('span','',`${name} · ${count.toLocaleString()}`)));
    $('result-types-summary').textContent=`Every card type (${types.length})`;$('result-types-all').hidden=!types.length;$('result-types-all').open=false;
  }
  function element(tag, className, text) {
    const node=document.createElement(tag);if(className)node.className=className;if(text!==undefined)node.textContent=text;return node;
  }
  function glyph(name) {
    const node=element('span','glyph');node.setAttribute('aria-hidden','true');node.style.setProperty('--glyph',`url('/icons/${icons[name]||'action-triangle-glyph'}.svg')`);return node;
  }
  function setStatus(message,error=false,busy=false) {
    $('status').textContent=message;$('status').classList.toggle('error',error);$('status').classList.toggle('busy',busy);
  }
  // A floating note over the page: busy while a deck or PDF is being made, then a short-lived result.
  // #status says the same for screen readers, so this one is aria-hidden.
  function activity(message,{busy=false,error=false,timeout=0}={}) {
    const node=$('activity');clearTimeout(activityTimer);
    if(!message){node.hidden=true;return;}
    node.textContent=message;node.classList.toggle('busy',busy);node.classList.toggle('error',error);node.hidden=false;
    if(timeout)activityTimer=setTimeout(()=>{node.hidden=true;},timeout);
  }
  function reveal(id) {
    $(id).scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth',block:'nearest'});
  }
  // Time left on the floating note, the usual way: what is left over the rate of the last few seconds, rounded
  // coarsely so it reads steadily. Generation reports each stage in its own units (cards, the deck put together,
  // sheets written), each with its own time left; an export its pages, and before there is a rate this device's
  // average seconds per sheet times the deck's sheets. Kept in this browser's storage only.
  const timingKey='ttrpg.timing.v3';
  function timing(){try{return JSON.parse(localStorage.getItem(timingKey)||'null')||{};}catch(_){return {};}}
  function keepTiming(value){try{localStorage.setItem(timingKey,JSON.stringify(value));}catch(_){}}
  // Each run adds its seconds and its count to the totals, the older runs halved: a big deck counts for more than a
  // small one, a recent run for more than an old one. A rate is offered only for a deck up to twice the biggest this
  // device has made: a small deck's rate overstates a big one (its fixed costs weigh more, its pieces run less in
  // parallel: on a Galaxy S26 the SRD took 0.0015 s an entry, the full library 0.0009).
  function learn(name,seconds,count){
    if(!(seconds>0)||!(count>0)||!isFinite(seconds))return;
    const saved=timing(),old=saved[name]||{seconds:0,count:0,largest:0};
    keepTiming({...saved,[name]:{seconds:old.seconds/2+seconds,count:old.count/2+count,largest:Math.max(old.largest||0,count)}});
  }
  function rate(name,size){const r=timing()[name];return r&&r.count&&size<=2*(r.largest||0)?r.seconds/r.count:null;}

  // Seconds left from the progress reported (0..1 at seconds elapsed): what is left over the rate across the last
  // half of the time since the work began to move (2%: a phone reads its library, or starts its printers, first),
  // five seconds at least; said once a tenth is done.
  function eta(){
    const seen=[];let began=null;
    return (fraction,elapsed)=>{
      if(began===null&&fraction>=0.02)began=elapsed;
      if(began===null)return null;
      seen.push([elapsed,fraction]);
      const window=Math.max(5,(elapsed-began)/2);
      while(seen.length>2&&seen[1][0]<=elapsed-window)seen.shift();
      const [since,from]=seen[0];
      return fraction>=0.1&&fraction>from&&elapsed>since?(1-fraction)*(elapsed-since)/(fraction-from):null;
    };
  }
  function timeLeft(seconds){
    if(seconds<10)return 'a few seconds left';
    if(seconds<90)return `about ${Math.round(seconds/5)*5} s left`;
    return `about ${Math.round(seconds/60)} min left`;
  }
  function selectCategory(name,include) {
    state.selected=include?[...new Set([...state.selected,name])]:state.selected.filter(n=>n!==name);
    if(include)state.active=name;
    persist();renderLibrary();renderFilters();renderSummary();
  }
  function renderLibrary() {
    const container=$('category-list');container.replaceChildren();
    const query=$('category-search').value.trim().toLocaleLowerCase();let visible=0;
    for(const name of names) {
      if(query&&!`${name} ${catalog[name].subtitle||''}`.toLocaleLowerCase().includes(query))continue;
      visible++;
      const row=element('div','category-row');row.classList.toggle('selected',state.selected.includes(name));row.classList.toggle('active',state.active===name);
      const input=element('input');input.type='checkbox';input.checked=state.selected.includes(name);input.setAttribute('aria-label',`Include ${name} in deck`);input.dataset.category=name;
      input.addEventListener('change',()=>selectCategory(name,input.checked));
      const button=element('button','category-button');button.type='button';button.append(glyph(name),element('span','',name));button.setAttribute('aria-pressed',String(state.active===name));
      button.addEventListener('click',()=>{state.active=name;persist();renderLibrary();renderFilters();});
      row.append(input,button);container.append(row);
    }
    if(!visible)container.append(element('div','no-results','No matching categories.'));
    $('selected-count').textContent=`${state.selected.length} selected`;
    const all=names.length>0&&names.every(name=>state.selected.includes(name));
    $('select-all').textContent=all?'Clear all':'Select all';$('select-all').disabled=!names.length;
  }
  function displayValue(key,value) {
    if(key==='size')return {T:'Tiny',S:'Small',M:'Medium',L:'Large',H:'Huge',G:'Gargantuan',C:'Colossal'}[value]||value;
    if(key==='cr')return value;
    return labels[value]||String(value).charAt(0).toUpperCase()+String(value).slice(1);
  }
  function normalizedFilters(name) {
    const result={};
    for(const [key,values] of Object.entries(state.filters[name]||{})) {
      const allowed=catalog[name].filters?.[key]||[];
      const selected=values.filter(value=>allowed.includes(value));
      if(selected.length&&selected.length!==allowed.length)result[key]=selected;
    }
    return result;
  }
  function renderFilters() {
    const container=$('filter-panel');container.replaceChildren();const name=state.active;
    if(!name){container.append(element('h2','','Your library is empty.'),element('p','help','Open Data setup to install a compatible dataset.'));return;}
    const heading=element('div','editor-heading'),title=element('div');title.append(element('div','eyebrow','Content selection'),element('h2','',name));
    const reset=element('button','quiet small-button','Reset filters');reset.addEventListener('click',()=>{state.filters[name]={};persist();renderFilters();renderSummary();});heading.append(title,reset);
    const include=element('label','include-toggle'),checkbox=element('input');checkbox.type='checkbox';checkbox.checked=state.selected.includes(name);checkbox.addEventListener('change',()=>selectCategory(name,checkbox.checked));include.append(checkbox,document.createTextNode(`Include ${name} in this deck`));
    container.append(heading,include,element('p','editor-description',catalog[name].subtitle||'Leave a filter group empty to include every value.'));
    for(const [key,values] of Object.entries(catalog[name].filters||{})) {
      const group=element('fieldset','filter-group'),legend=element('legend','filter-legend');legend.append(document.createTextNode(filterNames[key]||pretty(key)),element('small','','Empty means all'));
      const controls=element('div','filter-controls'),selection=element('span','help');const resetGroup=element('button','group-reset','Reset group');resetGroup.type='button';resetGroup.setAttribute('aria-label',`Reset ${filterNames[key]||key} filter`);
      const chips=element('div','filter-chips');
      const update=()=>{const count=(state.filters[name]?.[key]||[]).length;selection.textContent=count&&count<values.length?`${count} selected`:'All values';};
      values.forEach((value,index)=>{
        const label=element('label','filter-chip'),input=element('input');input.type='checkbox';input.value=value;input.checked=(state.filters[name]?.[key]||[]).includes(value);input.dataset.datasetName=name;input.dataset.filterKey=key;
        label.classList.toggle('selected',input.checked);label.append(input,document.createTextNode(displayValue(key,value)));
        input.addEventListener('change',()=>{state.filters[name]||={};const current=new Set(state.filters[name][key]||[]);input.checked?current.add(value):current.delete(value);state.filters[name][key]=[...current];label.classList.toggle('selected',input.checked);persist();update();renderSummary();});
        chips.append(label);
      });
      resetGroup.addEventListener('click',()=>{state.filters[name]||={};state.filters[name][key]=[];chips.querySelectorAll('input').forEach(input=>{input.checked=false;input.parentElement.classList.remove('selected');});persist();update();renderSummary();});
      controls.append(selection,resetGroup);group.append(legend,controls,chips);container.append(group);update();
    }
    if(!Object.keys(catalog[name].filters||{}).length)container.append(element('p','help','This category includes all available entries.'));
  }
  function renderSummary() {
    const count=state.selected.length;$('summary-title').textContent=count?`${count} ${count===1?'category':'categories'}.`:'A fresh start.';
    $('summary-help').textContent=count?'Your selections are ready when you are.':'Select content from the library to begin.';
    const container=$('selection-summary');container.replaceChildren();
    names.filter(name=>state.selected.includes(name)).forEach(name=>{
      const entry=element('div','selection-entry'),remove=element('button','','×');remove.setAttribute('aria-label',`Remove ${name} from deck`);remove.addEventListener('click',()=>selectCategory(name,false));
      const filters=normalizedFilters(name),description=Object.entries(filters).map(([key,values])=>`${filterNames[key]||pretty(key)}: ${values.map(v=>displayValue(key,v)).join(', ')}`).join(' · ');
      entry.append(remove,element('strong','',name),element('span','',description||'All values included'));container.append(entry);
    });
    $('generateBtn').disabled=generating||!count;$('generateBacksBtn').disabled=generating;
    const ready=!generating&&count>0&&generatedSignature!==null&&generatedSignature===JSON.stringify(buildPayload('Cards'));
    $('generateBtn').hidden=ready;$('deck-actions').hidden=!ready;$('summary-export').disabled=exporting;
    $('appearance-label').textContent=uploads.background?'Custom background':state.assets.background===defaults.background?'Classic parchment':state.assets.background==='Default'?'Automatic artwork':pretty(state.assets.background);
  }
  function showSection(name) {
    for(const section of ['content','appearance']) {
      const active=name===section;$(`${section}-section`).hidden=!active;$(`${section}-tab`).classList.toggle('active',active);$(`${section}-tab`).setAttribute('aria-selected',String(active));
    }
  }
  function base64(bytes) {
    let binary='';for(let i=0;i<bytes.length;i+=4096)binary+=String.fromCharCode(...bytes.subarray(i,i+4096));return btoa(binary);
  }
  async function imageData(file) {
    const name=file.name.toLowerCase();
    if(name.endsWith('.png')) {
      const bytes=new Uint8Array(await file.arrayBuffer());
      if(![137,80,78,71,13,10,26,10].every((value,i)=>bytes[i]===value))throw new Error('The selected file is not a valid PNG.');
      return 'data:image/png;base64,'+base64(bytes);
    }
    if(!name.endsWith('.svg'))throw new Error('Choose an SVG or PNG file for custom artwork.');
    const text=await file.text(),parsed=new DOMParser().parseFromString(text,'image/svg+xml');
    if(parsed.querySelector('parsererror')||parsed.documentElement.localName!=='svg')throw new Error('The selected file is not a valid SVG.');
    return 'data:image/svg+xml;base64,'+base64(new TextEncoder().encode(text));
  }
  function renderAppearance() {
    const container=$('appearance-controls');container.replaceChildren();
    for(const [key,title,options,hint] of assetKinds) {
      const section=element('section','asset-control'),heading=element('div','asset-heading'),label=element('label','',title),reset=element('button','small-button quiet','Clear upload');reset.type='button';reset.hidden=!uploads[key];reset.setAttribute('aria-label',`Clear ${title.toLowerCase()} upload`);
      const select=element('select');select.id=`asset-${key}`;label.htmlFor=select.id;const automatic=element('option','','Automatic');automatic.value='Default';select.append(automatic);
      if(key==='emblem'){const none=element('option','','None');none.value='None';select.append(none);}
      (options||[]).forEach(name=>{const option=element('option','',pretty(name));option.value=name;select.append(option);});select.value=state.assets[key];
      const body=element('div','asset-body'),preview=element('div',`asset-preview ${transparentAssets.has(key)?'watermark':''}`),controls=element('div','asset-options'),file=element('input');file.type='file';file.accept='.svg,.png,image/svg+xml,image/png';file.id=`upload-${key}`;file.setAttribute('aria-label',`Upload custom ${title.toLowerCase()} SVG or PNG`);
      const description=element('p','help',uploads[key]?uploads[key].name:hint);
      const update=()=>{const chosen=state.assets[key];preview.style.backgroundImage=!uploads[key]&&chosen==='None'?'none':`url('${uploads[key]?.data||'/icons/'+encodeURIComponent(chosen==='Default'?defaults[key]:chosen)}')`;};
      select.addEventListener('change',()=>{state.assets[key]=select.value;persist();update();renderSummary();});
      file.addEventListener('change',async()=>{if(!file.files[0])return;try{const chosen=file.files[0];uploads[key]={name:chosen.name,data:await imageData(chosen)};description.textContent=chosen.name;reset.hidden=false;update();renderSummary();setStatus(`${title} artwork loaded.`);}catch(error){file.value='';setStatus(error.message,true);}});
      reset.addEventListener('click',()=>{delete uploads[key];file.value='';description.textContent=hint;reset.hidden=true;update();renderSummary();});
      heading.append(label,reset);controls.append(select,file,description);body.append(preview,controls);section.append(heading,body);container.append(section);update();
    }
    // The paper the PDF is made for. Cards are 2.5 × 3.5 inches on either; the sheet is centred on the page.
    const section=element('section','asset-control'),heading=element('div','asset-heading'),label=element('label','','PDF paper');
    const select=element('select');select.id='pdf-paper';label.htmlFor=select.id;
    papers.forEach(name=>{const option=element('option','',name==='A4'?'A4 (210 × 297 mm)':'Letter (8.5 × 11 in)');option.value=name;select.append(option);});
    select.value=state.paper;select.addEventListener('change',()=>{state.paper=select.value;persist();paperNote();});
    heading.append(label);section.append(heading,select,element('p','help','Cards print at 2.5 × 3.5 inches on either paper.'));container.append(section);
  }
  function paperNote(){const note=$('paper-note');if(note)note.textContent=`${state.paper} paper · 2.5 × 3.5 inch cards`;}
  function buildPayload(kind='Cards') {
    const payload={customAssets:{},selectedAssets:kind==='Backs'?{cardBack:state.assets.cardBack,emblem:state.assets.emblem}:{...state.assets}};
    for(const key of kind==='Backs'?['cardBack','emblem']:['background','watermark'])if(uploads[key])payload.customAssets[key]=uploads[key].data;
    if(kind==='Backs')return payload;
    payload.datasets=[];
    for(const name of names.filter(n=>state.selected.includes(n))) {
      const data=catalog[name],filters=normalizedFilters(name),content=filters.playtest;delete filters.playtest;
      // Each source material chosen (Official, Playtest, each added library) is a dataset of its own; none chosen is Official.
      const sources=[['Official',data.file],...(data.playtestFile?[['Playtest',data.playtestFile]]:[]),...(data.libraries||[]).map(library=>[library.name,library.file])];
      const chosen=sources.filter(([source])=>!content||content.includes(source));
      for(const [,file] of chosen.length?chosen:sources.slice(0,1))payload.datasets.push({name,file,filters:{...filters}});
    }
    return payload;
  }
  async function post(url,payload) {
    const response=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json','Accept':'application/json'},body:JSON.stringify(payload)});
    const type=response.headers.get('Content-Type')||'';
    const result=type.includes('application/json')?await response.json():{error:(await response.text()).replace(/<[^>]*>/g,' ').trim()};
    if(!response.ok||result.error)throw new Error(result.error||'The request could not be completed.');return result;
  }
  // As soon as a deck is made, the sheets a reader opens first (the deck's first, each category's first) are fitted one
  // at a time in an unseen frame and kept (SheetCache), so the viewer shows them at once. A new deck or an export stops it.
  let prefitRun=0;
  async function prefit(result){
    const run=++prefitRun;
    if(!result||!result.deck||!result.preview||typeof SheetCache==='undefined')return;
    SheetCache.trim(result.deck);
    const stem=result.preview.replace(/^.*\//,'').replace(/\.html$/,''),base=new URL(result.preview,location.href);
    const sheets=[...new Set([1,...(result.categories||[]).map(category=>category.first_sheet)])]
      .filter(number=>number>=1&&number<=result.sheet_count).slice(0,24);
    for(const number of sheets){
      if(run!==prefitRun)return;
      const file=`${stem}_sheet_${String(number).padStart(4,'0')}.html`;
      if(await SheetCache.has(file,result.deck))continue;
      const frame=document.createElement('iframe');frame.setAttribute('aria-hidden','true');frame.tabIndex=-1;
      // On the screen but unseen: the browser puts off a frame that is off it.
      frame.style.cssText='position:fixed;left:0;top:0;width:856px;height:1096px;border:0;opacity:0;pointer-events:none;z-index:-1';
      const fitted=new Promise(resolve=>{
        frame.addEventListener('load',()=>{
          const root=frame.contentDocument&&frame.contentDocument.documentElement;
          if(!root)return resolve(false);
          if(root.dataset.fitted)return resolve(true);
          const watch=new MutationObserver(()=>{if(root.dataset.fitted){watch.disconnect();resolve(true);}});
          watch.observe(root,{attributes:true,attributeFilter:['data-fitted']});
        });
        setTimeout(()=>resolve(false),30000);
      });
      frame.src=new URL(file,base).href;document.body.append(frame);
      if(await fitted&&run===prefitRun){try{await SheetCache.put(file,result.deck,SheetCache.capture(frame));}catch(e){}}
      frame.remove();
    }
  }
  // The deck last made. Opening the viewer leaves this page (in the app, in the same view), and Back loads it afresh:
  // the deck is shown again from here. The browser keeps it for this tab only (sessionStorage); the app keeps it across
  // restarts (localStorage), since Android may close the app in the background and the user expects the deck back.
  const deckKey='ttrpg.lastDeck.v1';
  const deckStore=(()=>{try{return config.platform==='android'?localStorage:sessionStorage;}catch(_){return null;}})();
  function showDeck(result,signature){
    $('result-panel').hidden=false;$('result-title').textContent=`${result.card_count.toLocaleString()} cards, ready to deal.`;
    $('result-detail').textContent=`${result.item_count.toLocaleString()} entries · ${result.sheet_count.toLocaleString()} sheets`;
    $('preview-link').href=result.preview;$('summary-open').href=result.preview;$('result-types').replaceChildren();
    generatedSignature=signature;renderCategories(result);prefit(result);
  }
  async function generate(kind) {
    prefitRun++;
    if(kind==='Cards')try{deckStore.removeItem(deckKey);}catch(_){}
    if(generating)return;
    const payload=buildPayload(kind);if(kind==='Cards'&&!payload.datasets.length){setStatus('Select at least one content category.');return;}
    if(kind==='Cards')generatedSignature=null;
    generating=true;renderSummary();setStatus(kind==='Cards'?'Generating your deck…':'Generating card backs…',false,true);
    const label=kind==='Cards'?'Generating your deck…':'Generating card backs…',started=performance.now();
    // The server reports how far the deck has got (GET /generate-status), one small request a second: the stage it
    // is at, how far through it, and so the time left in it.
    let live=null,asking=false;const lefts={};
    const ask=async()=>{if(asking||kind!=='Cards')return;asking=true;try{const answer=await (await fetch('/generate-status')).json();
      if(answer.state==='generating')live={...answer,seconds:(lefts[answer.stage]||=eta())(answer.fraction,answer.elapsed)};}catch(_){}finally{asking=false;}};
    const tick=()=>{
      const doing=!live?label:live.stage==='writing'?`Writing sheets… ${live.done.toLocaleString()} / ${live.total.toLocaleString()}`
        :`${live.stage==='assembling'?'Putting your deck together…':label}${live.fraction>=0.01?` ${Math.floor(live.fraction*100)}%`:''}`;
      activity(`${doing}${live?.seconds==null?'':' · '+timeLeft(live.seconds)}`,{busy:true});ask();
    };
    tick();const ticker=setInterval(tick,1000);
    $(kind==='Cards'?'result-panel':'backs-panel').hidden=true;
    try {
      const result=await post(kind==='Cards'?'/generate':'/generate_backs',payload);
      if(!result.card_count){setStatus('No cards matched these filters. Adjust the selection and try again.');activity('No cards matched these filters.',{error:true,timeout:5000});return;}
      if(kind==='Backs'){$('backs-panel').hidden=false;$('backs-preview-link').href=result.preview;activity('Card backs are ready.',{timeout:4000});}
      else {
        clearInterval(ticker);showDeck(result,JSON.stringify(payload));
        try{deckStore.setItem(deckKey,JSON.stringify({result,signature:generatedSignature}));}catch(_){}
        activity(`${result.card_count.toLocaleString()} cards ready · ${result.sheet_count.toLocaleString()} sheets`,{timeout:5000});
      }
      setStatus(kind==='Backs'?'Card backs are ready to preview or export.':'Your deck is ready. Preview it or save a complete PDF.');
      reveal(kind==='Backs'?'backs-panel':'result-panel');
    } catch(error){clearInterval(ticker);setStatus(error.message,true);activity(error.message,{error:true,timeout:7000});}finally{clearInterval(ticker);generating=false;renderSummary();}
  }
  async function exportPdf(kind) {
    prefitRun++;                 // the export has the device to itself
    if(exporting){setStatus('A PDF export is already in progress.');return;}
    exporting=true;pdfResult=null;$('export-panel').hidden=false;$('pdf-download').hidden=true;$('pdf-share').hidden=true;$('pdf-print').hidden=true;$('export-heading').textContent='Preparing your PDF';$('export-message').textContent=config.platform==='android'?'Keep the app open while the PDF is created.':'You can keep this window open while the PDF is created.';$('export-progress').removeAttribute('value');
    $('export-cards').disabled=true;$('export-backs').disabled=true;$('summary-export').disabled=true;
    activity('Preparing your PDF…',{busy:true});reveal('export-panel');
    try {
      const job=await post('/export-pdf',{kind,paper:state.paper}),started=performance.now(),left=eta();
      if(config.platform==='android'&&window.AndroidUI?.beginExport)window.AndroidUI.beginExport(job.id);
      let result;
      do {
        await new Promise(resolve=>setTimeout(resolve,700));
        const response=await fetch('/export-status?id='+encodeURIComponent(job.id));result=await response.json();
        if(!response.ok||result.state==='failed')throw new Error(result.error||'PDF export could not finish.');
        const total=result.total_sheets||0,complete=result.completed_sheets||0;
        $('export-progress-label').textContent=total?`${complete} / ${total} pages`:'';
        if(total){$('export-progress').max=total;$('export-progress').value=complete;}
        $('export-heading').textContent=result.phase==='assembling'?'Finishing your PDF':'Creating your PDF';
        const elapsed=(performance.now()-started)/1000,perSheet=total?rate('secondsPerSheet',total):null,seconds=total?left(complete/total,elapsed)??(perSheet?perSheet*total-elapsed:null):null;
        activity(result.phase==='assembling'?'Finishing your PDF…':total?`Exporting PDF… ${complete} / ${total}${seconds===null?'':' · '+timeLeft(seconds)}`:'Preparing your PDF…',{busy:true});
      } while(result.state!=='complete');
      if(result.total_sheets)learn('secondsPerSheet',(performance.now()-started)/1000,result.total_sheets);
      pdfResult=result;$('export-heading').textContent='Your PDF is ready.';$('export-message').textContent=`One complete PDF · ${(result.bytes/1000000).toFixed(1)} MB · Print at 100% on ${state.paper} paper.`;
      $('pdf-download').href=result.download;$('pdf-download').download=result.download.split('/').pop();$('pdf-download').hidden=false;
      $('pdf-share').hidden=!(config.platform==='android'&&window.AndroidUI?.sharePdf);
      $('pdf-print').hidden=!(config.platform==='android'&&window.AndroidUI?.printPdf);
      setStatus('PDF export complete.');
      activity(`PDF ready · ${(result.bytes/1000000).toFixed(1)} MB`,{timeout:5000});reveal('export-panel');
    } catch(error){$('export-heading').textContent='Export needs attention';$('export-message').textContent=error.message;setStatus(error.message,true);activity(error.message,{error:true,timeout:7000});}finally{exporting=false;$('export-cards').disabled=false;$('export-backs').disabled=false;$('summary-export').disabled=false;}
  }
  $('pdf-download').addEventListener('click',event=>{if(config.platform==='android'&&window.AndroidUI?.savePdf&&pdfResult){event.preventDefault();window.AndroidUI.savePdf(pdfResult.download.split('/').pop());}});
  $('pdf-share').addEventListener('click',()=>{if(pdfResult)window.AndroidUI?.sharePdf(pdfResult.download.split('/').pop());});
  $('pdf-print').addEventListener('click',()=>{if(pdfResult)window.AndroidUI?.printPdf(pdfResult.download.split('/').pop());});
  $('category-search').addEventListener('input',renderLibrary);
  ['content','appearance'].forEach(name=>$(`${name}-tab`).addEventListener('click',()=>showSection(name)));
  document.querySelector('.section-tabs').addEventListener('keydown',event=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(event.key)){event.preventDefault();const next=event.key==='Home'?'content':event.key==='End'?'appearance':$('content-tab').getAttribute('aria-selected')==='true'?'appearance':'content';showSection(next);$(`${next}-tab`).focus();}});
  $('show-appearance').addEventListener('click',()=>{showSection('appearance');$('appearance-tab').focus();});
  $('reset-appearance').addEventListener('click',()=>{state.assets={...defaults};Object.keys(uploads).forEach(key=>delete uploads[key]);persist();renderAppearance();renderSummary();});
  $('reset-deck').addEventListener('click',()=>{state.selected=[];state.filters={};state.assets={...defaults};Object.keys(uploads).forEach(key=>delete uploads[key]);$('category-search').value='';persist();renderLibrary();renderFilters();renderAppearance();renderSummary();setStatus('Deck selections reset.');});
  $('generateBtn').addEventListener('click',()=>generate('Cards'));$('generateBacksBtn').addEventListener('click',()=>generate('Backs'));
  $('export-cards').addEventListener('click',()=>exportPdf('Cards'));$('summary-export').addEventListener('click',()=>exportPdf('Cards'));
  $('select-all').addEventListener('click',()=>{const all=names.every(name=>state.selected.includes(name));state.selected=all?[]:[...names];persist();renderLibrary();renderFilters();renderSummary();});
 $('export-backs').addEventListener('click',()=>exportPdf('Backs'));
  window.WorkbenchTools={buildPayload,getSelection:()=>JSON.parse(JSON.stringify(state)),timeLeft,eta,learn,rate};
  if(config.platform==='android')document.querySelectorAll('a[target="_blank"]').forEach(link=>link.removeAttribute('target'));
  if(config.pdfExport===false){$('export-cards').hidden=true;$('export-backs').hidden=true;}
  renderLibrary();renderFilters();renderAppearance();paperNote();
  renderSummary();
  // Shown again only while its sheets are still there, and only if no new deck was started meanwhile.
  try{const last=JSON.parse(deckStore.getItem(deckKey)||'null');if(last&&last.result&&last.result.preview)fetch(last.result.preview,{method:'HEAD'}).then(response=>{
    if(!response.ok){deckStore.removeItem(deckKey);return;}
    if(generating||generatedSignature!==null)return;
    showDeck(last.result,last.signature);setStatus('Your deck is ready. Preview it or save a complete PDF.');renderSummary();}).catch(()=>{});}catch(_){}
})();
