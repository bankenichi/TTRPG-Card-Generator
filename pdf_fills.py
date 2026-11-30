"""Remove native-PDF seams between exactly adjacent translucent cell fills.

Only pure, path-inactive rectangle fills under an explicit simple RGB/alpha
state qualify. Geometry uses bounded raw decimal tokens; all other stream bytes
remain unchanged. A second parsed-operation check rejects misplaced matches.
This PDF serialization step does not change HTML, layout, text or splitting.
"""
from collections import defaultdict,deque
from decimal import Decimal,localcontext
import re

from pypdf.generic import ContentStream,DecodedStreamObject,NameObject

NUMBER=rb'[-+]?(?:\d+(?:\.\d*)?|\.\d+)'
SPACE=rb'[ \t]+'
RECT=rb'('+NUMBER+rb')'+SPACE+rb'('+NUMBER+rb')'+SPACE+rb'('+NUMBER+rb')'+SPACE+rb'('+NUMBER+rb') re\nf\n'
RECTANGLE=re.compile(RECT)
BLOCK=re.compile(rb'(?<!\S)(?P<prefix>'+NUMBER+SPACE+NUMBER+SPACE+NUMBER+rb' rg\n/[A-Za-z0-9]+ gs\n)(?P<rectangles>(?:'+RECT+rb'){2,})')


def parse(raw):
    stream=DecodedStreamObject();stream.set_data(raw)
    return ContentStream(stream,None).operations


def key(ops):return tuple((tuple(args),op) for args,op in ops)


def safe_blocks(ops,states):
    result=defaultdict(deque);path=False;i=0
    while i<len(ops):
        args,op=ops[i]
        state=states.get(ops[i-1][0][0]) if i>0 and ops[i-1][1]==b'gs' else None
        if state is not None:state=state.get_object()
        eligible=(not path and op==b're' and len(args)==4 and i>=2 and ops[i-2][1]==b'rg'
                  and state is not None and set(state)=={'/ca','/BM'} and state['/BM']=='/Normal'
                  and 0<float(state['/ca'])<1 and i+1<len(ops) and ops[i+1]==([],b'f'))
        if eligible:
            end=i
            while end+1<len(ops) and ops[end][1]==b're' and len(ops[end][0])==4 and ops[end+1]==([],b'f'):end+=2
            result[key(ops[i-2:end])].append((i-2,end))
            i=end;path=False;continue
        if op in {b'm',b'l',b'c',b'v',b'y',b'h',b're'}:path=True
        if op in {b'S',b's',b'f',b'F',b'f*',b'B',b'B*',b'b',b'b*',b'n'}:path=False
        i+=1
    return result


def combine(raw):
    pieces=[];count=0
    with localcontext() as context:
        context.prec=256
        for match in RECTANGLE.finditer(raw):
            tokens=match.groups()
            if any(len(t)>64 for t in tokens):return raw,0
            values=tuple(Decimal(t.decode('ascii')) for t in tokens)
            x,y,w,h=values
            if pieces:
                previous=pieces[-1];px,py,pw,ph=previous['values']
                if min(w,h,pw,ph)>0 and y==py and h==ph and px+pw==x:
                    total=pw+w
                    previous['values']=(px,py,total,ph)
                    old=previous['tokens']
                    previous['tokens']=(old[0],old[1],format(total,'f').encode('ascii'),old[3])
                    previous['raw']=b' '.join(previous['tokens'])+b' re\nf\n'
                    count+=1;continue
            pieces.append({'tokens':tokens,'values':values,'raw':match.group()})
    return b''.join(p['raw'] for p in pieces),count


# The full parse of a sheet takes 0.14 s in pypdf, and proving a change takes
# two. Chromium's streams hold only numbers, names, hex strings, arrays of
# those, and operators. In such a stream a match that starts at a token
# boundary is a run of whole operations, so its position settles everything the
# parse was needed for. Any construct in which a look-alike could hide (literal
# strings, comments, dictionaries, inline images, loose hex strings or arrays,
# keywords) sends the whole stream down the parsed route instead, and so does
# any candidate that is not plainly eligible where it stands. One fixed form
# is let through: the letters Chromium attaches to a ligature glyph, a short
# string without white space, in which no fill block can be spelled.
BOUNDARY_BEFORE=rb'(?<![^\s\]>])'
BOUNDARY_AFTER=rb'(?![^\s\[<])'
HIDING_PLACE=re.compile(rb'[()%{}]|<(?![0-9A-Fa-f]*>)|'+BOUNDARY_BEFORE+rb'(?:BI|true|false|null)'+BOUNDARY_AFTER)
PLAIN_ARRAY=re.compile(rb'\[(?:\s*(?:<[0-9A-Fa-f]*>|'+NUMBER+rb'))*\s*\]')
PATH_OPERATOR=re.compile(BOUNDARY_BEFORE+rb'(?:(m|l|c|v|y|h|re)|S|s|f\*?|F|B\*?|b\*?|n)'+BOUNDARY_AFTER)
OPERATOR_BEFORE=re.compile(rb'(?:^|[\s\]>])[A-Za-z*\'"]+$')
MORE_RECTANGLES=re.compile(rb'\s*'+NUMBER+rb'\s+'+NUMBER+rb'\s+'+NUMBER+rb'\s+'+NUMBER+rb'\s+re\s+f'+BOUNDARY_AFTER)
LIGATURE=re.compile(rb'/Span<</ActualText (?:\((?:[^()\\\s]|\\[()\\])*\)|<[0-9A-Fa-f]*>) >> BDC'+BOUNDARY_AFTER)
STATE_NAME=re.compile(rb'\n(/[A-Za-z0-9]+) gs\n')


def reviewed(state):
    if state is None:return False
    state=state.get_object()
    return set(state)=={'/ca','/BM'} and state['/BM']=='/Normal' and 0<float(state['/ca'])<1


PREFIX=re.compile(rb'(?<!\S)'+NUMBER+SPACE+NUMBER+SPACE+NUMBER+rb' rg\n/[A-Za-z0-9]+ gs\n')


def _blocks(raw):
    """BLOCK.finditer(raw), without trying every byte of a long stream. Every block holds
    " rg\n/", and its colour (three numbers before "rg") sits on that line: the one place a
    block can start is found there, and BLOCK is tried at that place alone. Blocks are found
    in order and do not overlap, as finditer finds them."""
    position=0
    while True:
        hit=raw.find(b' rg\n/',position)
        if hit<0:return
        line=max(position,raw.rfind(b'\n',0,hit)+1)
        prefix=PREFIX.search(raw,line)
        match=BLOCK.match(raw,prefix.start()) if prefix is not None and prefix.start()<=hit else None
        if match is None:
            position=hit+1
            continue
        yield match
        position=match.end()


def _last_path_operator(raw,start):
    """The last path operator that starts before `start`, or None. A block starts after white
    space, so no operator runs across `start`: one found in a window just before it is the one a
    search of the whole stream would end on. A page has thousands of path operators and a few
    blocks, so only the bytes before each block are searched, widening until one is found."""
    window,low=1024,start
    while True:
        low=max(0,low-window)
        last=None
        for last in PATH_OPERATOR.finditer(raw,low,start):pass
        if last is not None or low==0:return last
        window*=4


def positional(raw,states):
    """Join fills by position; None when the stream needs the parsed route."""
    source=raw
    raw=LIGATURE.sub(lambda match:b' '*len(match.group()),source)        # same length: positions are unchanged
    if HIDING_PLACE.search(raw) or not raw.count(b'[')==raw.count(b']')==len(PLAIN_ARRAY.findall(raw)):return None
    pieces=[];end=0;total=0
    for match in _blocks(raw):
        start=match.start()
        before=raw[max(0,start-40):start].rstrip()
        if before and not OPERATOR_BEFORE.search(before):return None        # operands in front of the colour
        if start>40 and not before:return None
        last=_last_path_operator(raw,start)
        if last is not None and last.group(1) is not None:return None       # a path is still open
        if MORE_RECTANGLES.match(raw,match.end()):return None               # the run continues in another spelling
        if not reviewed(states.get(STATE_NAME.search(match['prefix']).group(1).decode('ascii'))):continue
        rectangles,count=combine(match['rectangles'])
        if not count:continue
        pieces.append(source[end:start]);pieces.append(match['prefix']+rectangles);end=match.end();total+=count
    if not total:return source,0
    pieces.append(source[end:])
    return b''.join(pieces),total


def normalize_raw(raw,states):
    # Nothing can change without a candidate.
    if BLOCK.search(raw) is None:return raw,0
    result=positional(raw,states)
    return parsed(raw,states) if result is None else result


def parsed(raw,states):
    original=parse(raw);available=safe_blocks(original,states);changes=[];total=0
    def replace(match):
        nonlocal total
        candidate=parse(match.group());blocks=available.get(key(candidate))
        if not blocks:return match.group()
        start,end=blocks.popleft()
        rectangles,count=combine(match['rectangles'])
        if not count:return match.group()
        replacement=match['prefix']+rectangles
        changes.append((start,end,parse(replacement)));total+=count
        return replacement
    result=BLOCK.sub(replace,raw)
    if not total:return raw,0
    expected=[];end=0
    for start,stop,replacement in sorted(changes,key=lambda c:c[0]):
        if start<end:raise ValueError('Overlapping PDF fill transformations')
        expected.extend(original[end:start]);expected.extend(replacement);end=stop
    expected.extend(original[end:])
    if parse(result)!=expected:raise ValueError('PDF fill transformation changed other drawing commands')
    return result,total


def coalesce_native_fills(page,writer):
    contents=page.get_contents()
    if contents is None:return 0
    states=page['/Resources'].get('/ExtGState',{})
    result,count=normalize_raw(contents.get_data(),states)
    if count:
        stream=DecodedStreamObject();stream.set_data(result)
        page[NameObject('/Contents')]=writer._add_object(stream.flate_encode())
    return count
