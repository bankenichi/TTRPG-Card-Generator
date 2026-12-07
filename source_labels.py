"""Presentation-only source labels; card selection and layout stay in the engine."""
from html import escape,unescape
from html.parser import HTMLParser
import json
from pathlib import Path
import re

from data_paths import discover_data_root,is_within


def load_source_labels(data_root=None):
    root=data_root or discover_data_root()
    if not root:return {}
    root=Path(root);labels={}
    def read(path):
        try:
            data=json.loads(path.read_text(encoding='utf-8'))
            return data if isinstance(data,dict) else {}
        except (OSError,json.JSONDecodeError):return {}
    for name,key in [('books.json','book'),('adventures.json','adventure')]:
        for book in read(root/'data'/name).get(key,[]):
            code=str(book.get('source') or book.get('id') or '')
            if code:labels.setdefault(code.casefold(),{'code':code,'label':code,'full':str(book.get('name') or code)})
    for directory in ('prerelease','homebrew'):
        folder=root/directory
        for relative in read(folder/'index.json').get('toImport',[]):
            if not isinstance(relative,str):continue
            path=folder/relative
            if not is_within(path,folder):continue  # never read outside the tree; labels are cosmetic
            for source in read(path).get('_meta',{}).get('sources',[]):
                code=str(source.get('json') or '')
                if code:labels.setdefault(code.casefold(),{'code':code,'label':str(source.get('abbreviation') or code),'full':str(source.get('full') or code)})
    # Added libraries (additional_library) sit beside the data root and name their sources in library.json.
    additional=root.parent/'additional'
    if additional.is_dir():
        for info in sorted(additional.glob('*/library.json')):
            for source in read(info).get('sources',[]):
                code=str(source.get('json') or '') if isinstance(source,dict) else ''
                if code:labels.setdefault(code.casefold(),{'code':code,'label':str(source.get('abbreviation') or code),'full':str(source.get('full') or code)})
    return labels


class _SourceLabels(HTMLParser):
    """Preserve the document verbatim except the source span in metadata rows."""
    VOID={'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}
    def __init__(self,labels):
        super().__init__(convert_charrefs=False)
        self.labels=labels;self.output=[];self.stack=[];self.capture=None;self.changed=0;self.used={}

    def emit(self,text):
        (self.capture['parts'] if self.capture else self.output).append(text)

    def handle_starttag(self,tag,attrs):
        raw=self.get_starttag_text();attributes=dict(attrs)
        parent=self.stack[-1] if self.stack else ('',{})
        is_source=(tag=='span' and parent[0]=='div' and 'meta' in parent[1].get('class','').split()
                   and re.search(r'font-style\s*:\s*italic',attributes.get('style',''),re.I))
        if is_source and self.capture is None:
            self.capture={'start':raw,'attrs':attrs,'parts':[],'depth':len(self.stack)+1,'complex':False}
        else:
            if self.capture:self.capture['complex']=True
            self.emit(raw)
        if tag not in self.VOID:self.stack.append((tag,attributes))

    def handle_endtag(self,tag):
        if self.capture and tag=='span' and len(self.stack)==self.capture['depth']:
            capture=self.capture;self.capture=None
            inner=''.join(capture['parts']);visible=unescape(inner)
            base,suffix=visible.rsplit(' p.',1) if ' p.' in visible else (visible,None)
            attrs=dict(capture['attrs']);code=attrs.get('data-source-id',base)
            source=self.labels.get(code.casefold())
            if source and not capture['complex']:
                label=source['label']+(' p.'+suffix if suffix is not None else '')
                attrs['title']=source['full']+' ['+source['code']+']';attrs['data-source-id']=source['code']
                start='<span'+''.join(' '+key+(f'="{escape(value,quote=True)}"' if value is not None else '') for key,value in attrs.items())+'>'
                self.output.extend((start,escape(label),'</span>'))
                self.changed+=label!=visible;self.used[source['code']]=source
            else:self.output.extend((capture['start'],inner,'</span>'))
        else:self.emit('</'+tag+'>')
        if self.stack:
            for index in range(len(self.stack)-1,-1,-1):
                if self.stack[index][0]==tag:
                    del self.stack[index:];break

    def handle_data(self,data):self.emit(data)
    def handle_entityref(self,name):self.emit('&'+name+';')
    def handle_charref(self,name):self.emit('&#'+name+';')
    def handle_comment(self,data):self.emit('<!--'+data+'-->')
    def handle_decl(self,decl):self.emit('<!'+decl+'>')
    def handle_pi(self,data):self.emit('<?'+data+'>')
    def handle_startendtag(self,tag,attrs):self.emit(self.get_starttag_text())


def label_sources(document,labels=None,data_root=None):
    """(the deck with its source labels, {'changed_labels': ..., 'sources': ...})."""
    labels=load_source_labels(data_root) if labels is None else labels
    quick=_label_meta_blocks(document,labels)
    if quick is not None:return quick
    parser=_SourceLabels(labels)
    parser.feed(document);parser.close()
    if parser.capture:raise ValueError('Generated source metadata span is incomplete')
    return ''.join(parser.output),{'changed_labels':parser.changed,'sources':parser.used}


# Parsing a whole deck to change one span a card took a quarter of generating it. Labels only
# change inside the engine's <div class="meta"> blocks, so those are parsed alone (the same parser,
# so the same result) and everything else is kept as it is. Anything a block-by-block pass could
# read differently from a parse of the whole deck (a nested or unclosed block, markup a parser
# would rewrite outside the blocks) sends the deck down the whole-document route instead.
_META_OPEN='<div class="meta">'
_SCRIPTS=re.compile(r'<(script|style)\b[^>]*>.*?</\1\s*>',re.S|re.I)
_REWRITTEN=re.compile(r'</[A-Za-z][^>]*\s>|</[A-Za-z]*[A-Z]')
# An "&" that starts no character reference ("D&D"). The parser reads "&D" as a reference and writes
# it back as "&D;", which a browser shows as text: "D&D; community". Such an "&" is kept as written.
_BARE_AMPERSAND=re.compile(r'&(?![A-Za-z][A-Za-z0-9]*;|#[0-9]+;|#[xX][0-9A-Fa-f]+;)')


def _label_meta_blocks(document,labels):
    # Outside the blocks the whole-document parser re-emits everything verbatim except a few
    # spellings it normalizes (an upper-case or spaced end tag); a deck with any of them takes
    # that route, so the result is the same. A bare "&" it would spoil (see _BARE_AMPERSAND) is
    # kept as it is outside the blocks, and written "&amp;" inside them, which shows the same.
    # The deck's own fit <script> (and <style>) are passed through verbatim by that parser as well.
    markup=_SCRIPTS.sub('',document)
    if _REWRITTEN.search(markup):return None
    pieces,position,changed,used=[],0,0,{}
    while True:
        start=document.find(_META_OPEN,position)
        if start<0:break
        end=document.find('</div>',start)
        if end<0:return None
        end+=len('</div>')
        block=document[start:end]
        if '<div' in block[len(_META_OPEN):]:return None

        parser=_SourceLabels(labels);parser.feed(_BARE_AMPERSAND.sub('&amp;',block));parser.close()
        if parser.capture or parser.stack:return None
        pieces.append(document[position:start]);pieces.append(''.join(parser.output))
        changed+=parser.changed;used.update(parser.used);position=end
    pieces.append(document[position:])
    return ''.join(pieces),{'changed_labels':changed,'sources':used}



def apply_source_labels(path,labels=None,data_root=None):
    path=Path(path)
    # Line ends are kept as they are: decks are written with "\n" on every platform.
    with path.open(encoding='utf-8',newline='') as source:original=source.read()
    result,report=label_sources(original,labels,data_root)
    if result!=original:
        with path.open('w',encoding='utf-8',newline='') as output:output.write(result)
    return report
