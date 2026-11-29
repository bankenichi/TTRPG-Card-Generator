"""Capture the fitted HTML layout without introducing PDF-specific card styling."""
import hashlib
import json
import unicodedata
from collections import Counter


def text_signature(text):
    # Reading order differs for rotated cards and columns. Compare all visible
    # characters, including symbols and multiplicity; glyph positions are checked
    # separately in the full-catalog verifier.
    counts = Counter(c for c in unicodedata.normalize('NFKC', text).casefold()
                     if not c.isspace() and unicodedata.category(c)!='Cf')
    return hashlib.sha256(json.dumps(sorted(counts.items()), ensure_ascii=False).encode('utf-8')).hexdigest()


CAPTURE_LAYOUT = r"""includeCharacters => [...document.querySelectorAll('.page')].map(sheet => {
  const origin=sheet.getBoundingClientRect(),round=n=>Math.round(n*10000)/10000;
  const bounds=element=>{const r=element.getBoundingClientRect();return [r.x-origin.x,r.y-origin.y,r.width,r.height].map(round)};
  return {width:round(origin.width),height:round(origin.height),cards:[...sheet.querySelectorAll('.card-slot')].map(slot=>{
    const card=slot.querySelector('.card')||slot;
    const result={bounds:bounds(card),title:card.querySelector('.title')?.innerText||'',text:card.innerText,
      landscape:card.classList.contains('landscape'),
      elements:[...card.querySelectorAll('.title,.meta,.content-inner p,th,td,li,.card-footer')].map(e=>bounds(e)),lines:[]};
    // One box per line of each piece of text: where the printed glyphs have to be.
    const texts=document.createTreeWalker(card,NodeFilter.SHOW_TEXT),span=document.createRange();let piece;
    while(piece=texts.nextNode()){
      if(!/\S/.test(piece.data))continue;
      span.selectNodeContents(piece);
      for(const r of span.getClientRects())if(r.width&&r.height)result.lines.push([r.x-origin.x,r.y-origin.y,r.width,r.height].map(round));
    }
    if(includeCharacters){
      result.characters=[];
      const walker=document.createTreeWalker(card,NodeFilter.SHOW_TEXT),range=document.createRange();let node;
      while(node=walker.nextNode()){
        const transform=getComputedStyle(node.parentElement).textTransform;
        for(let offset=0;offset<node.length;offset++){
          let value=node.data[offset];if(!/[\p{L}\p{N}]/u.test(value))continue;
          if(transform==='uppercase')value=value.toUpperCase();
          if(transform==='lowercase')value=value.toLowerCase();
          range.setStart(node,offset);range.setEnd(node,offset+1);
          for(const rect of range.getClientRects())if(rect.width&&rect.height)
            result.characters.push([value,round(rect.x-origin.x),round(rect.y-origin.y),round(rect.width),round(rect.height)]);
        }
      }
    }
    return result;
  })};
})"""


CHECK_OVERFLOW = """() => [...document.querySelectorAll('.card')].flatMap(card=>{
  const old=card.style.transform;card.style.transform='none';
  const wrapper=card.querySelector('.content-wrapper'),inner=card.querySelector('.content-inner');
  // Element boxes are measured in zoomed pixels when the sheet is laid out
  // zoomed (the PDF exporter does this); the allowance is 1.5 sheet pixels.
  const slack=1.5*(parseFloat(getComputedStyle(document.documentElement).zoom)||1);
  const bounds=wrapper.getBoundingClientRect(),outside=r=>r.left<bounds.left-slack || r.right>bounds.right+slack ||
    r.top<bounds.top-slack || r.bottom>bounds.bottom+slack;
  // scrollHeight includes trailing margins; text Range boxes include font
  // ascender space above the first line. Neither is painted content. Check
  // the renderer's flow blocks and table borders without those false alarms.
  const blocks=[...inner.querySelectorAll('p,table,li,.card-nested,div')].filter(e=>
    e.tagName!=='DIV' || e.matches('.card-nested') ||
    ![...e.children].some(child=>child.matches('div,p,table,ul,ol,li')));
  const bad=blocks.some(e=>
    outside(e.getBoundingClientRect()) || e.scrollWidth>e.clientWidth+1) ||
    [...card.querySelectorAll('.header,.title,.meta,.card-footer')].some(e=>e.scrollWidth>e.clientWidth+1);
  card.style.transform=old;return bad?[card.querySelector('.title').textContent.trim()]:[];
})"""


PRINT_SHEET_CSS = """
@page{size:Letter;margin:0}
html,body{margin:0!important;padding:0!important;background:white!important}
.page{margin:0!important;break-after:page!important;break-inside:avoid!important}
.page:last-of-type{break-after:auto!important;page-break-after:auto!important}
.deck-navigation{display:none!important}
*{-webkit-print-color-adjust:exact!important;print-color-adjust:exact!important}
.content-inner,.content-inner *{orphans:1!important;widows:1!important}
"""
# The last rule: left to its defaults (two lines each), a browser may break a
# two-column card's text differently when it prints than it did on screen. On
# screen the WebView lets a paragraph leave one line in a column when that is
# what fits; printing, it holds two lines together, the column grows by a line
# and the card's last line is cut off. With the rule both agree, and
# pdf_pages.verify_positions checks that they did.


FIT_CARDS = """async()=>{
    await document.fonts.ready;
    if(window.fitCards)await window.fitCards();
    else if(typeof window.onload==='function')window.onload();
    window.cardLayoutReady=true;
}"""

# A card background drawn through an SVG filter (the parchment texture) is
# rasterized by Chromium at print resolution for every card on every sheet:
# about 1.2 of the 1.4 seconds a sheet took to print, and 6 MB of output.
# Draw each distinct background once at the same 300 DPI and hand Chromium
# the bitmap. An opaque background is handed over as JPEG at quality 0.95:
# Chromium copies JPEG data into the PDF as it is, while it compresses any
# other bitmap again on every print call (0.4 s per sheet in the Android
# WebView). Transparent parts (the parchment's rounded corners) are filled
# with the colour the element itself paints underneath them, which is what
# showed through; with no opaque colour underneath the bitmap stays a PNG.
# The bitmap is named once in a style rule and shared by every card that uses
# it, on this sheet and on later sheets shown in the same page. Layout and
# text are untouched; the caller compares the layout before and after.
RASTER_BACKGROUNDS = r"""async (known) => {
  const SCALE = 300 / 96, QUALITY = 0.95, made = {};
  const state = window.__rasterBackgrounds = window.__rasterBackgrounds || {images: {}, classes: {}, style: null};
  Object.assign(state.images, known || {});
  if (!state.style || !state.style.isConnected) {
    state.style = document.createElement('style'); state.classes = {};
    document.head.append(state.style);
  }
  const source = value => (/^url\("(data:image\/svg\+xml[^"]*)"\)$/.exec(value) || [])[1];
  const text = uri => { try { const comma = uri.indexOf(','); return /;base64/.test(uri.slice(0, comma)) ? atob(uri.slice(comma + 1)) : decodeURIComponent(uri.slice(comma + 1)); } catch (error) { return ''; } };
  const targets = [];
  for (const card of document.querySelectorAll('.card'))
    targets.push({element: card, uri: source(getComputedStyle(card, '::before').backgroundImage), width: card.clientWidth, height: card.clientHeight,
                  under: getComputedStyle(card).backgroundColor,
                  rule: (name, image) => `.card.${name}{--bg-uri:url("${image}") !important}`});
  for (const back of document.querySelectorAll('.card-back'))
    targets.push({element: back, uri: source(getComputedStyle(back).backgroundImage), width: back.clientWidth, height: back.clientHeight,
                  under: getComputedStyle(back).backgroundColor,
                  rule: (name, image) => `.card-back.${name}{background-image:url("${image}") !important}`});
  for (const target of targets) {
    if (!target.uri || !target.width || !target.height) continue;
    const under = /^rgb\(/.test(target.under) ? target.under : '';  // rgba(...) is not opaque
    const key = target.uri.length + ':' + target.width + 'x' + target.height + ':' + under + ':' + target.uri.slice(-96);
    let bitmap = state.images[key];
    if (bitmap === undefined) {
      const svg = text(target.uri);
      if (!/<filter[\s>]/i.test(svg)) { made[key] = state.images[key] = ''; continue; }  // plain vector artwork prints fast as it is
      const image = new Image(); image.src = target.uri; await image.decode();
      const canvas = document.createElement('canvas');
      canvas.width = Math.round(target.width * SCALE); canvas.height = Math.round(target.height * SCALE);
      let x = 0, y = 0, w = canvas.width, h = canvas.height;
      if (!/preserveAspectRatio\s*=\s*["']none/i.test(svg) && image.naturalWidth && image.naturalHeight) {
        const fit = Math.min(w / image.naturalWidth, h / image.naturalHeight);
        x = (w - image.naturalWidth * fit) / 2; y = (h - image.naturalHeight * fit) / 2;
        w = image.naturalWidth * fit; h = image.naturalHeight * fit;
      }
      const context = canvas.getContext('2d');
      if (under) { context.fillStyle = under; context.fillRect(0, 0, canvas.width, canvas.height); }
      context.drawImage(image, x, y, w, h);
      const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
      let opaque = true;
      for (let index = 3; index < pixels.length; index += 4) if (pixels[index] !== 255) { opaque = false; break; }
      bitmap = made[key] = state.images[key] = opaque ? canvas.toDataURL('image/jpeg', QUALITY) : canvas.toDataURL('image/png');
    }
    if (!bitmap) continue;
    const kind = target.element.classList.contains('card') ? 'card' : 'back';
    let name = state.classes[kind + key];
    if (!name) {
      name = state.classes[kind + key] = 'raster-background-' + Object.keys(state.classes).length;
      state.style.sheet.insertRule(target.rule(name, bitmap), state.style.sheet.cssRules.length);
    }
    target.element.classList.add(name);
  }
  return made;
}"""


def validate_layout(layout):
    for sheet in layout:
        if (sheet['width'],sheet['height']) != (816,1056):
            raise ValueError('Rendered sheet dimensions differ from Letter paper')
        for index, card in enumerate(sheet['cards']):
            expected=(48+(index%3)*240,24+(index//3)*336,240,336)
            if any(abs(a-b)>0.01 for a,b in zip(card['bounds'],expected,strict=True)):
                raise ValueError('Card position differs from the established 3x3 print layout')
