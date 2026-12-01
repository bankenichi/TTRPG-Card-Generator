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
  const state = {selected:[],filters:{},assets:{...defaults},active:catalog.Items?'Items':names[0]};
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
  // Countdowns on the floating note, at no cost to the device. A deck is predicted as this device's average seconds
  // per entry times the entries the deck asks for (the catalog counts each category's; a filter keeps its share of
  // the values); a PDF as its average seconds per sheet times the deck's sheets. Each run adds to the average by its
  // size, so a full library is foreseen at its own size, not at the size of the last deck. As the work goes on the
  // estimate hands over to the pace it is seen to go at; a device's first run, with nothing to go by, has only that.
  // The note follows the estimate at the clock's pace (steady). Kept in this browser's storage only.
  const timingKey='ttrpg.timing.v2';
  function timing(){try{return JSON.parse(localStorage.getItem(timingKey)||'null')||{};}catch(_){return {};}}
  function keepTiming(value){try{localStorage.setItem(timingKey,JSON.stringify(value));}catch(_){}}
  // A run counts by its size (up to a cap, so the device's present pace counts most): a full library outweighs a
  // small deck, whose fixed costs and smaller share of parallel work make each card dearer (S26: 0.0017 s an entry
  // on the SRD, 0.00085 on the full library).
  const learnedWeight={secondsPerEntry:40000,secondsPerSheet:4000};
  function learn(name,seconds,count){
    if(!(seconds>0)||!(count>0)||!isFinite(seconds))return;
    const saved=timing(),weight=saved[name]?Math.min(saved[name+'Weight']||0,learnedWeight[name]||count):0;
    keepTiming({...saved,[name]:((saved[name]||0)*weight+seconds)/(weight+count),[name+'Weight']:weight+count});
  }
  // What the note shows: the estimate, followed at between three quarters of a second and two seconds a second (up to
  // three and a half while it is far above the estimate), so it never drops in chunks, stalls or climbs; a correction
  // is spread over the seconds that follow.
  function steady(){
    let shown=null,at=0;
    return (left,now)=>{
      if(left===null||left===undefined||!isFinite(left))return shown;
      if(shown===null){shown=Math.max(0,left);at=now;return shown;}
      const dt=Math.max(0,(now-at)/1000),natural=shown-dt;at=now;
      const extra=1+Math.min(1.5,Math.max(0,natural-left)/10);
      shown=Math.max(0,natural+Math.max(-extra*dt,Math.min(0.25*dt,left-natural)));return shown;
    };
  }
  function expectedEntries(payload){
    let total=0;
    for(const dataset of payload.datasets||[]){
      const data=catalog[dataset.name]||{};let share=1;
      for(const [key,values] of Object.entries(dataset.filters||{})){const all=data.filters?.[key]||[];if(all.length&&values.length)share*=values.length/all.length;}
      total+=(data.count||0)*share;
    }
    return total;
  }
  // Seconds left: the prediction, counted down steadily; or, with nothing to go by, the pace of the progress reported
  // (from the first report: it comes late, loading and starting the printers, and the rest goes faster).
  // Time left: the prediction (this device's seconds per entry or sheet times this deck's count), counted down. With
  // `follow` it hands over to the pace measured since the first report as the work gets done (half each halfway, all
  // pace at the end). With no prediction, the pace.
  function estimator(predicted, follow = false, start = 0.1, trust = 1) {
    // The pace over the recent half of the time (3 s at least): a burst at the start, such as many small categories
    // finishing at once on six processes, does not make the rest look quick. No pace before `start` of the work
    // (generation on a phone goes unevenly until about half: a device's first deck counts its seconds until then).
    // `trust` (0..1): how far the prediction is to be believed once there is a pace, by how much the rate was learned
    // on (a rate from a small deck says little of a big one: its fixed costs and smaller parallel share weigh more).
    const seen = [];
    return (fraction, elapsed) => {
      if (fraction > 0) seen.push([elapsed, fraction]);
      let pace = null;
      if (fraction >= start && seen.length > 1) {
        const window = Math.max(3, elapsed / 2);
        let from = seen[0];
        for (const point of seen) { if (point[0] <= elapsed - window) from = point; else break; }
        if (fraction > from[1] && elapsed > from[0]) pace = (1 - fraction) * (elapsed - from[0]) / (fraction - from[1]);
      }
      if (!predicted) return pace;
      if (pace === null || !follow) return predicted - elapsed;
      const believed = (1 - fraction) * Math.max(0, Math.min(1, trust));
      return believed * (predicted - elapsed) + (1 - believed) * pace;
    };
  }

  function timeLeft(seconds) {
    if(seconds<1.5)return 'almost done';
    const s=seconds<30?Math.ceil(seconds):Math.round(seconds/5)*5;
    return s<60?`about ${s} s left`:`about ${Math.floor(s/60)} min${s%60?` ${s%60} s`:''} left`;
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
  }
  function buildPayload(kind='Cards') {
    const payload={customAssets:{},selectedAssets:kind==='Backs'?{cardBack:state.assets.cardBack,emblem:state.assets.emblem}:{...state.assets}};
    for(const key of kind==='Backs'?['cardBack','emblem']:['background','watermark'])if(uploads[key])payload.customAssets[key]=uploads[key].data;
    if(kind==='Backs')return payload;
    payload.datasets=[];
    for(const name of names.filter(n=>state.selected.includes(n))) {
      const data=catalog[name],filters=normalizedFilters(name),content=filters.playtest;delete filters.playtest;
      const official=!content||content.includes('Official'),playtest=!content||content.includes('Playtest');
      if(data.playtestFile&&official&&playtest) {
        payload.datasets.push({name,file:data.file,filters:{...filters}},{name,file:data.playtestFile,filters:{...filters}});
      } else payload.datasets.push({name,file:data.playtestFile&&playtest&&!official?data.playtestFile:data.file,filters});
    }
    return payload;
  }
  async function post(url,payload) {
    const response=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json','Accept':'application/json'},body:JSON.stringify(payload)});
    const type=response.headers.get('Content-Type')||'';
    const result=type.includes('application/json')?await response.json():{error:(await response.text()).replace(/<[^>]*>/g,' ').trim()};
    if(!response.ok||result.error)throw new Error(result.error||'The request could not be completed.');return result;
  }
  async function generate(kind) {
    if(generating)return;
    const payload=buildPayload(kind);if(kind==='Cards'&&!payload.datasets.length){setStatus('Select at least one content category.');return;}
    if(kind==='Cards')generatedSignature=null;
    generating=true;renderSummary();setStatus(kind==='Cards'?'Generating your deck…':'Generating card backs…',false,true);
    const label=kind==='Cards'?'Generating your deck…':'Generating card backs…',started=performance.now();
    const entries=expectedEntries(payload),learned=timing(),perEntry=learned.secondsPerEntry,predicted=kind==='Cards'&&perEntry&&entries?perEntry*entries:null;
    // The server reports how far the deck has got (GET /generate-status: share done, seconds so far); the
    // note shows the time left at that rate. Until the first report, this device's last time for the same
    // deck, if any, else the seconds so far. The note moves twice a second; one small request a second, never two at once.
    let live=null,asking=false,ticks=0;const estimate=estimator(predicted,true,0.5,entries?(learned.secondsPerEntryWeight||0)/entries:0),show=steady();
    const ask=async()=>{if(asking||kind!=='Cards')return;asking=true;try{const answer=await (await fetch('/generate-status')).json();
      if(answer.state==='generating')live={fraction:answer.fraction,elapsed:answer.elapsed,at:performance.now()};}catch(_){}finally{asking=false;}};
    const tick=()=>{
      const elapsed=(performance.now()-started)/1000;
      const left=show(estimate(live?live.fraction:0,live?live.elapsed+(performance.now()-live.at)/1000:elapsed),performance.now());
      activity(left===null?`${label} ${Math.floor(elapsed)} s`:`${label} ${timeLeft(left)}`,{busy:true});if(ticks++%2===0)ask();
    };
    tick();const ticker=setInterval(tick,500);
    $(kind==='Cards'?'result-panel':'backs-panel').hidden=true;
    try {
      const result=await post(kind==='Cards'?'/generate':'/generate_backs',payload);
      if(!result.card_count){setStatus('No cards matched these filters. Adjust the selection and try again.');activity('No cards matched these filters.',{error:true,timeout:5000});return;}
      if(kind==='Backs'){$('backs-panel').hidden=false;$('backs-preview-link').href=result.preview;activity('Card backs are ready.',{timeout:4000});}
      else {
        $('result-panel').hidden=false;$('result-title').textContent=`${result.card_count.toLocaleString()} cards, ready to deal.`;
        $('result-detail').textContent=`${result.item_count.toLocaleString()} entries · ${result.sheet_count.toLocaleString()} sheets · Letter paper`;
        $('preview-link').href=result.preview;$('summary-open').href=result.preview;$('result-types').replaceChildren();
        generatedSignature=JSON.stringify(payload);clearInterval(ticker);if(entries)learn('secondsPerEntry',(performance.now()-started)/1000,entries);
        activity(`${result.card_count.toLocaleString()} cards ready · ${result.sheet_count.toLocaleString()} sheets`,{timeout:5000});
        renderCategories(result);
      }
      setStatus(kind==='Backs'?'Card backs are ready to preview or export.':'Your deck is ready. Preview it or save a complete PDF.');
      reveal(kind==='Backs'?'backs-panel':'result-panel');
    } catch(error){clearInterval(ticker);setStatus(error.message,true);activity(error.message,{error:true,timeout:7000});}finally{clearInterval(ticker);generating=false;renderSummary();}
  }
  async function exportPdf(kind) {
    if(exporting){setStatus('A PDF export is already in progress.');return;}
    exporting=true;pdfResult=null;$('export-panel').hidden=false;$('pdf-download').hidden=true;$('pdf-share').hidden=true;$('pdf-print').hidden=true;$('export-heading').textContent='Preparing your PDF';$('export-message').textContent=config.platform==='android'?'Keep the app open while the PDF is created.':'You can keep this window open while the PDF is created.';$('export-progress').removeAttribute('value');
    $('export-cards').disabled=true;$('export-backs').disabled=true;$('summary-export').disabled=true;
    activity('Preparing your PDF…',{busy:true});reveal('export-panel');
    try {
      const job=await post('/export-pdf',{kind}),started=performance.now(),learned=timing(),perSheet=learned.secondsPerSheet,show=steady();let estimate=null;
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
        if(total&&!estimate)estimate=estimator(perSheet?total*perSheet:null,true,0.1,(learned.secondsPerSheetWeight||0)/total);
        const elapsed=(performance.now()-started)/1000,left=estimate?show(estimate(complete/total,elapsed),performance.now()):null;
        activity(result.phase==='assembling'?'Finishing your PDF…':total?`Exporting PDF… ${complete} / ${total}${left===null?'':' · '+timeLeft(left)}`:'Preparing your PDF…',{busy:true});
      } while(result.state!=='complete');
      if(result.total_sheets)learn('secondsPerSheet',(performance.now()-started)/1000,result.total_sheets);
      pdfResult=result;$('export-heading').textContent='Your PDF is ready.';$('export-message').textContent=`One complete PDF · ${(result.bytes/1000000).toFixed(1)} MB · Print at 100% on Letter paper.`;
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
  window.WorkbenchTools={buildPayload,getSelection:()=>JSON.parse(JSON.stringify(state)),timeLeft,estimator,steady,expectedEntries,learn,timing};
  if(config.platform==='android')document.querySelectorAll('a[target="_blank"]').forEach(link=>link.removeAttribute('target'));
  if(config.pdfExport===false){$('export-cards').hidden=true;$('export-backs').hidden=true;}
  renderLibrary();renderFilters();renderAppearance();renderSummary();
})();
