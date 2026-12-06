// Fitted deck sheets, kept for the viewer. A sheet fits its cards when it loads, which takes a few seconds on a phone;
// once fitted, its page (scripts left out: it is fitted already) is kept here, so the viewer can show it at once. The
// workbench fits the sheets a reader opens first as soon as a deck is generated (prefit). Kept in this browser's
// IndexedDB by sheet file and deck token: a new deck has a new token, so a sheet of an older deck under the same
// file name is never shown for it. The viewer works as before when the store is unavailable.
const SheetCache=(()=>{
  const LIMIT=80;                 // sheets kept, the oldest dropped first
  let opened=null;
  function database(){
    if(!opened)opened=new Promise(resolve=>{
      try{const request=indexedDB.open('ttrpg-fitted-sheets',1);
        request.onupgradeneeded=()=>request.result.createObjectStore('sheets');
        request.onsuccess=()=>resolve(request.result);request.onerror=()=>resolve(null);}
      catch(e){resolve(null);}
    });
    return opened;
  }
  async function run(mode,work){
    const db=await database();if(!db)return null;
    return new Promise(resolve=>{
      try{const transaction=db.transaction('sheets',mode),request=work(transaction.objectStore('sheets'));
        transaction.oncomplete=()=>resolve(request?request.result:null);transaction.onerror=transaction.onabort=()=>resolve(null);}
      catch(e){resolve(null);}
    });
  }
  // A fitted sheet's page as it stands: its scripts left out, its addresses read against the sheet's own.
  function capture(frame){
    const doc=frame.contentDocument,copy=doc.documentElement.cloneNode(true);
    copy.querySelectorAll('script').forEach(script=>script.remove());
    const head=copy.querySelector('head');
    if(head){const base=doc.createElement('base');base.href=frame.contentWindow.location.href;head.prepend(base);}
    return '<!DOCTYPE html>'+copy.outerHTML;
  }
  async function get(file,deck){
    if(!deck)return null;
    const held=await run('readonly',store=>store.get(file));
    return held&&held.deck===deck?held.html:null;
  }
  async function put(file,deck,html){
    if(!deck||!html)return;
    await run('readwrite',store=>store.put({deck,html,at:Date.now()},file));
    trim(deck);
  }
  async function has(file,deck){return (await get(file,deck))!==null;}
  // Sheets of other decks go; past LIMIT, the oldest of this one.
  async function trim(deck){
    const db=await database();if(!db)return;
    try{
      const transaction=db.transaction('sheets','readwrite'),store=transaction.objectStore('sheets'),kept=[];
      store.openCursor().onsuccess=event=>{
        const cursor=event.target.result;
        if(cursor){if(cursor.value.deck!==deck)cursor.delete();else kept.push([cursor.value.at,cursor.key]);cursor.continue();}
        else kept.sort((a,b)=>a[0]-b[0]).slice(0,Math.max(0,kept.length-LIMIT)).forEach(([,key])=>store.delete(key));
      };
    }catch(e){}
  }
  return {get,put,has,capture,trim};
})();
