"""Capture the fitted HTML layout without introducing PDF-specific card styling."""
import base64
import hashlib
import json
import unicodedata
from collections import Counter
from pathlib import Path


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
    const size=selector=>{const e=card.querySelector(selector);return e?parseFloat(getComputedStyle(e).fontSize):null};
    const inner=card.querySelector('.content-inner');
    const result={bounds:bounds(card),title:card.querySelector('.title')?.innerText||'',text:card.innerText,
      landscape:card.classList.contains('landscape'),
      // What the fit script settled on: body, title, type line, footer and table cell sizes, line height, columns.
      fit:inner?{body:size('.content-inner'),title:size('.title'),meta:size('.meta'),footer:size('.card-footer'),cell:size('.content-inner td,.content-inner th'),
        lineHeight:getComputedStyle(inner).lineHeight,columns:getComputedStyle(inner).columnCount,
        tables:inner.querySelectorAll('table.card-table').length,tablesSet:inner.querySelectorAll('table.card-table > colgroup.fitted-columns').length}:null,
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
  const wrapper=card.querySelector('.content-wrapper'),inner=card.querySelector('.content-inner');
  if(!wrapper||!inner)return [];  // a card back: artwork only, nothing to overflow
  const old=card.style.transform;card.style.transform='none';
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
.page{contain:strict!important}
"""
# The containment: several sheets are printed in one call (pdf_export.PRINT_GROUP_SHEETS),
# and a sheet that is one fragment of a longer print had its two-column cards balanced
# differently than when printed alone. Contained, each sheet lays out on its own.

# Chromium loads a mask image (the card icon, watermark and divider) only for what is on
# screen when printing starts, and applies the rest after the print: on every sheet below
# the first those elements printed as solid boxes of their colour. Decoding every mask the
# page uses first means the print finds them all ready. The masks are images a card names
# in its own style attribute (--icon-uri, --watermark-uri, --divider-uri), so every image
# named in a style attribute is decoded: reading those is much cheaper than asking every
# element and pseudo-element for its computed mask. Images decoded for an earlier group of
# sheets in the same page are kept (so they stay in the image cache) and not decoded again.
DECODE_MASKS = r"""async () => {
  const kept = window.__decodedImages = window.__decodedImages || new Map(), fresh = [];
  for (const element of document.querySelectorAll('[style*="url("]'))
    for (const found of element.getAttribute('style').matchAll(/url\((['"]?)(data:[^'")]+)\1\)/g))
      if (!kept.has(found[2])) { const image = new Image(); image.src = found[2]; kept.set(found[2], image); fresh.push(image); }
  await Promise.all(fresh.map(image => image.decode().catch(() => null)));
  return fresh.length;
}"""
# The last rule: left to its defaults (two lines each), a browser may break a
# two-column card's text differently when it prints than it did on screen. On
# screen the WebView lets a paragraph leave one line in a column when that is
# what fits; printing, it holds two lines together, the column grows by a line
# and the card's last line is cut off. With the rule both agree, and
# pdf_pages.verify_positions checks that they did.


# Every font face is loaded before anything is measured: the fit script gives
# each element the face made for its size (render_assets.font_css), and a face
# that is still loading would be measured as some other font. Once every face is
# loaded (the Android exporter keeps its page from one print call to the next)
# there is nothing to wait for, and waiting would cost a layout: document.fonts.ready
# lays the sheets just swapped in out at their default sizes, which the fit then
# changes at once (15% of a desktop fit).
# The exporters also give the fit script a first guess for each card's size (fit_guess.js, with the
# model in fit_guess.json): read from the card's text, it starts each card's search where the card is
# expected to settle, so the search lays it out fewer times. The guess only moves where the search
# starts; the sizes it finds are the same.
_GUESS = (Path(__file__).resolve().parent / 'fit_guess.js').read_text(encoding='utf-8').strip()
_GUESS_MODEL = (Path(__file__).resolve().parent / 'fit_guess.json').read_text(encoding='utf-8').strip()
FIT_CARDS = """async()=>{
    if(!window.fitGuess)window.fitGuess=(__GUESS__)(__GUESS_MODEL__);
    if(![...document.fonts].every(face=>face.status==='loaded')){
        await Promise.all([...document.fonts].map(face=>face.load()));
        await document.fonts.ready;
    }
    if(window.fitCards)await window.fitCards();
    else if(typeof window.onload==='function')await window.onload();
    window.cardLayoutReady=true;
}""".replace('__GUESS_MODEL__', _GUESS_MODEL).replace('__GUESS__', _GUESS)

# A card background drawn through an SVG filter (the parchment texture) is
# rasterized by Chromium at print resolution for every card on every sheet:
# about 1.2 of the 1.4 seconds a sheet took to print, and 6 MB of output. So
# each distinct background is put on the sheet as one bitmap, named once in a
# style rule and shared by every card that uses it, on this sheet and on later
# sheets shown in the same page. Layout and text are untouched; the caller
# compares the layout before and after.
#
# Where the bitmap comes from decides whether two platforms print the same
# pixels. No two browser builds rasterize the noise filter alike, so the
# bundled backgrounds are not drawn here at all: their bitmaps ("plates") were
# drawn once and ship with the app (see tools/build_background_plates.py and
# background_plates below). A plate is an opaque JPEG. Square artwork (the
# bundled parchment) is clipped only by the card's frame; artwork with rounded
# corners is clipped to them, outside of which the card's colour shows as it
# does on screen. Chromium copies JPEG data into the PDF as it is, so every
# platform's PDF holds the same bytes.
#
# Any other filtered background (the user's own artwork) is still drawn here,
# once, at the same 300 DPI, by the browser that prints, and so is only as
# alike between platforms as their rasterizers are. An opaque result is handed
# over as JPEG at quality 0.95, because Chromium compresses any other bitmap
# again on every print call (0.4 s per sheet in the Android WebView).
# Transparent parts are filled with the colour the element itself paints
# underneath them, which is what showed through; with no opaque colour
# underneath the bitmap stays a PNG.
RASTER_BACKGROUNDS = r"""async ([known, plates]) => {
  const SCALE = 300 / 96, QUALITY = 0.95, made = {};
  const state = window.__rasterBackgrounds = window.__rasterBackgrounds || {images: {}, classes: {}, ready: {}, style: null};
  Object.assign(state.images, known || {});
  if (!state.style || !state.style.isConnected) {
    state.style = document.createElement('style'); state.classes = {};
    document.head.append(state.style);
  }
  const source = value => (/^url\("(data:image\/svg\+xml[^"]*)"\)$/.exec(value) || [])[1];
  const text = uri => { try { const comma = uri.indexOf(','); return /;base64/.test(uri.slice(0, comma)) ? atob(uri.slice(comma + 1)) : decodeURIComponent(uri.slice(comma + 1)); } catch (error) { return ''; } };
  const clip = radius => radius ? `border-radius:${radius[0]} / ${radius[1]} !important` : '';
  const targets = [];
  for (const card of document.querySelectorAll('.card'))
    targets.push({element: card, uri: source(getComputedStyle(card, '::before').backgroundImage), width: card.clientWidth, height: card.clientHeight,
                  under: getComputedStyle(card).backgroundColor,
                  // A plate is cut to the card's inside already (the artwork as grown): it fills the inside exactly.
                  rules: (name, image, radius, plate) => [`.card.${name}{--bg-uri:url("${image}") !important}`].concat(
                    plate ? [`.card.${name}::before{top:0;left:0;right:0;bottom:0}`] : [],
                    radius ? [`.card.${name}::before{${clip(radius)}}`] : [])});
  for (const back of document.querySelectorAll('.card-back'))
    targets.push({element: back, uri: source(getComputedStyle(back).backgroundImage), width: back.clientWidth, height: back.clientHeight,
                  under: getComputedStyle(back).backgroundColor,
                  rules: (name, image, radius) => [`.card-back.${name}{background-image:url("${image}") !important;${clip(radius)}}`]});
  for (const target of targets) {
    if (!target.uri || !target.width || !target.height) continue;
    const size = target.width + 'x' + target.height, plate = (plates || []).find(item => item.uri === target.uri && item.sizes[size]);
    let key, bitmap, radius = null;
    if (plate) {
      key = 'plate:' + plate.name + ':' + size; bitmap = plate.sizes[size]; radius = plate.radius;
    } else {
      const under = /^rgb\(/.test(target.under) ? target.under : '';  // rgba(...) is not opaque
      key = target.uri.length + ':' + size + ':' + under + ':' + target.uri.slice(-96);
      bitmap = state.images[key];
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
    }
    if (!bitmap) continue;
    const kind = target.element.classList.contains('card') ? 'card' : 'back';
    let name = state.classes[kind + key];
    if (!name) {
      name = state.classes[kind + key] = 'raster-background-' + Object.keys(state.classes).length;
      for (const rule of target.rules(name, bitmap, radius, !!plate)) state.style.sheet.insertRule(rule, state.style.sheet.cssRules.length);
    }
    if (!state.ready[key]) {
      // The bitmap has to be decoded before the sheet prints.
      const loaded = new Image(); loaded.src = bitmap; await loaded.decode(); state.ready[key] = true;
    }
    target.element.classList.add(name);
  }
  return made;
}"""


PLATES = Path(__file__).resolve().parent / 'plates'
_plates = None


def background_plates(document=None):
    """Pre-rendered bitmaps of the bundled backgrounds, for RASTER_BACKGROUNDS.

    Each entry names the artwork by the data address the card engine gives it,
    the bitmap for every size it is shown at, and the rounded corners to clip
    it to. With `document`, only the backgrounds that document uses. Artwork
    the user has replaced in the icons folder has no plate and is drawn by the
    browser, as any other artwork is.
    """
    global _plates
    if _plates is None:
        from card_engine import load_svg_as_data_uri
        loaded = []
        manifest = json.loads((PLATES / 'manifest.json').read_text(encoding='utf-8')) if (PLATES / 'manifest.json').is_file() else {}
        for entry in manifest.get('backgrounds', []):
            artwork = PLATES.parent / 'icons' / entry['svg']
            if not artwork.is_file() or hashlib.sha256(artwork.read_bytes()).hexdigest() != entry['svg_sha256']:
                continue
            sizes = {}
            for size, plate in entry['plates'].items():
                data = (PLATES / plate['file']).read_bytes()
                if hashlib.sha256(data).hexdigest() != plate['sha256']:
                    raise ValueError('Bundled background bitmap is damaged: ' + plate['file'])
                sizes[size] = 'data:image/jpeg;base64,' + base64.b64encode(data).decode('ascii')
            loaded.append({'name': entry['svg'], 'uri': load_svg_as_data_uri(entry['svg'], force_stretch=True),
                           'radius': entry['radius'], 'sizes': sizes})
        _plates = loaded
    if document is None:
        return _plates
    return [plate for plate in _plates if plate['uri'] in document]


def validate_layout(layout):
    for sheet in layout:
        if (sheet['width'],sheet['height']) != (816,1056):
            raise ValueError('Rendered sheet dimensions differ from Letter paper')
        for index, card in enumerate(sheet['cards']):
            expected=(48+(index%3)*240,24+(index//3)*336,240,336)
            if any(abs(a-b)>0.01 for a,b in zip(card['bounds'],expected,strict=True)):
                raise ValueError('Card position differs from the established 3x3 print layout')
