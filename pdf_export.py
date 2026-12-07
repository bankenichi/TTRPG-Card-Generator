"""Compact native Chromium PDFs of the existing fitted HTML card renderer.

How an export runs:

1. The deck's sheets are shared out over worker processes. Each worker keeps
   one Chromium open and lays its sheets out 16 at a time (see
   PRINT_GROUP_SHEETS), refusing any card that overflows. pdf_draw.js then writes
   their PDF content straight from the fitted page (pdf_writer, see DRAW); what
   it does not cover Chromium prints. The first call's sheets, or every sheet in
   VERIFY, are checked in full.
2. The workers' parts are joined (pdf_pages.merge_parts).
3. In VERIFY, every page of the merged file is checked again, in parallel.
4. The working folder is removed, whether the export finished or not.
"""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parent
JOBS = ROOT / '.pdf-jobs'
DPI = 300
# Sheets per print call. A call costs about 200 ms whatever it holds, so sheets
# are printed 16 at a time (34 ms a sheet on a desktop). Two things used to make
# a later sheet of a call print differently from the same sheet printed alone:
# Chromium loads a mask image only for what is on screen when printing starts
# and applies the rest after the call (the icon, watermark and divider of later
# sheets became solid boxes; see pdf_layout.DECODE_MASKS), and it balanced a
# two-column card differently when its sheet was one fragment of a longer
# print (pdf_layout.PRINT_SHEET_CSS contains each sheet). With both handled the
# full library prints alike either way (1,595 sheets checked, 2/255 at most).
PRINT_GROUP_SHEETS = 16
# Sheets are laid out at their real size: one device pixel per CSS pixel, the
# scale every Chromium prints at and the one the Android exporter fits at, so
# the layout that is fitted and checked is the layout that prints, and it is
# the same on both platforms (text baselines land on the same whole pixels).
LAYOUT_ZOOM = 1
# Chromium on Windows measures text exactly only while Windows smooths screen
# fonts, which is the default. With smoothing switched off it places every
# glyph on a whole pixel, also when printing, and the letters of a word sit up
# to half a point from where the font puts them ("Instantane ous"). On such a
# machine the sheet is laid out zoomed and printed scaled back, which makes
# that grid 1/8 px: measured over the SRD deck, the letter-pair error falls
# from -0.44..+0.37 pt (5th to 95th percentile) to -0.04..+0.04 pt. The fit
# script and every check run in the zoomed layout, so what is verified is what
# prints; but that PDF is not, pixel for pixel, the one a machine with exact
# text measurement or the Android app makes, and the result says so
# (exact_text_metrics).
ROUNDED_LAYOUT_ZOOM = 8
# Width of a line of text without kerning or ligatures: exact to 1/64 px when
# glyph advances are not rounded, a whole number of pixels when they are.
MEASURE_TEXT = """async([family,size,text])=>{
    await Promise.all([...document.fonts].map(face=>face.load()));
    const probe=document.createElement('span');
    probe.style.cssText=`position:absolute;white-space:nowrap;font-kerning:none;font-variant-ligatures:none;font:${size}px '${family}'`;
    probe.textContent=text;document.body.append(probe);
    const width=probe.getBoundingClientRect().width;probe.remove();return width;
}"""
MAX_WORKERS = 8
# A worker writes its sheets out in parts of this many. Within a part the
# repeated images and fonts are stored once, which keeps the working folder
# small; a part never grows, so that clean-up stays cheap however long the deck.
PART_SHEETS = 24
# Exports check only what protects the user: every card fits (no clipped text), every printed
# sheet is one Letter page, and the first sheet of each export is checked in full: its layout
# unchanged by printing and every glyph on its fitted line, which is what a browser that prints
# text differently would break. VERIFY (the tests, the parity runs, evidence) checks every
# sheet that way and then every page of the merged file.
VERIFY = os.environ.get('TTRPG_VERIFY_EXPORT') == '1'
# Sheets are drawn into the PDF by pdf_draw.js (pdf_writer) rather than printed by Chromium, which on a
# desktop takes 40 ms a sheet to repaint what is already laid out. A sheet the drawing does not cover
# (pdf_draw.js names what) is printed as before. TTRPG_CHROMIUM_PRINT=1 prints every sheet.
DRAW = os.environ.get('TTRPG_CHROMIUM_PRINT') != '1'
WORK_PREFIX = '.render-'
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(ROOT / "pdf-browser"))

from pdf_layout import FIT_CARDS, RASTER_BACKGROUNDS  # shared with the Android exporter


def _pid_running(pid):
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle: return False
        try:
            code = wintypes.DWORD()
            return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _write_json(path, value):
    path = Path(path)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, indent=2), encoding='utf-8')
    os.replace(temp, path)


def _owner_running(directory):
    try:
        return _pid_running(int((Path(directory) / 'pid').read_text(encoding='ascii')))
    except (OSError, ValueError):
        return False


def remove_stale_work(directory):
    """Delete working folders left by exports that are no longer running."""
    removed = 0
    for work in Path(directory).glob(WORK_PREFIX + '*'):
        if work.is_dir() and not _owner_running(work):
            shutil.rmtree(work, ignore_errors=True)
            removed += not work.exists()
    return removed


def _remove_finished_jobs(kind):
    """Keep one finished PDF per kind: drop older jobs with their snapshots and PDFs."""
    if not JOBS.is_dir():
        return
    for directory in JOBS.iterdir():
        if not directory.is_dir():
            continue
        try:
            status = json.loads((directory / 'status.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            status = {}
        if status.get('state') in ('queued', 'rendering') and _owner_running(directory):
            continue
        outputs = list(ROOT.glob(f'Custom_Deck_*_{directory.name}.pdf'))
        if status.get('state') == 'complete' and outputs and not any(p.name.startswith(f'Custom_Deck_{kind}_') for p in outputs):
            continue  # the other kind's finished PDF is still on offer
        for leftover in outputs:
            leftover.with_suffix('.verification.json').unlink(missing_ok=True)
            leftover.unlink(missing_ok=True)
        shutil.rmtree(directory, ignore_errors=True)


def start_export(kind, paper='Letter'):
    if kind not in ('Cards', 'Backs'):
        raise ValueError('Choose cards or backs')
    if paper not in PAPERS:
        raise ValueError('Choose Letter or A4 paper')
    JOBS.mkdir(exist_ok=True)
    for status_path in JOBS.glob('*/status.json'):
        status = json.loads(status_path.read_text(encoding='utf-8'))
        if status.get('state') in ('queued', 'rendering'):
            pid_path = status_path.parent / 'pid'
            if not pid_path.exists() or not _pid_running(int(pid_path.read_text())):
                status['state'] = 'failed'
                status['error'] = 'Export process stopped; start a new export.'
                _write_json(status_path, status)
            else:
                raise ValueError('Another PDF export is running; wait for it to finish')
    source = ROOT / f'Custom_Deck_{kind}.html'
    if not source.is_file():
        raise ValueError('Generate the deck before exporting it')
    # Nothing is running: clear what crashed or superseded exports left behind.
    remove_stale_work(ROOT)
    _remove_finished_jobs(kind)
    manifest_path = source.with_suffix('.manifest.json')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists() else {'files': [source.name]}
    job_id = uuid.uuid4().hex
    directory = JOBS / job_id
    directory.mkdir()
    files = []
    for name in manifest['files']:
        if Path(name).name != name or not name.startswith(f'Custom_Deck_{kind}') or not name.endswith('.html'):
            raise ValueError('Invalid deck manifest')
        snapshot = directory / name
        snapshot.write_bytes((ROOT / name).read_bytes())
        files.append(str(snapshot))
    status_path = directory / 'status.json'
    _write_json(status_path, {'state': 'queued', 'completed_sheets': 0})
    job_path = directory / 'job.json'
    output = ROOT / f'Custom_Deck_{kind}_{job_id}.pdf'
    _write_json(job_path, {'files': files, 'output': str(output), 'status': str(status_path), 'paper': paper})
    process = subprocess.Popen([sys.executable, '-s', str(Path(__file__).resolve()), '--job', str(job_path.resolve())],
                               cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    # The worker owns status updates; PID is separately recorded to avoid update races.
    (directory / 'pid').write_text(str(process.pid), encoding='ascii')
    return job_id


def export_status(job_id):
    if not isinstance(job_id, str) or len(job_id) != 32 or any(c not in '0123456789abcdef' for c in job_id):
        raise ValueError('Invalid export id')
    directory = JOBS / job_id
    status = json.loads((directory / 'status.json').read_text(encoding='utf-8'))
    if status.get('state') in ('queued', 'rendering') and (directory / 'pid').exists():
        if not _pid_running(int((directory / 'pid').read_text())):
            status.update(state='failed', error='Export process stopped; start a new export.')
    return status


# Shared with the Android exporter, which runs the same checks on its own sheets.
from pdf_pages import PAPERS, compact_pdf, content_hash as _content_hash, set_paper, verify_page as _verify_page, verify_positions


def _merge_parts(parts, output):
    # Joined as bytes with duplicates written once (pdf_pages.merge_parts); every page is checked after.
    from pdf_pages import merge_parts
    return merge_parts(parts, output)


def write_pdf_batches(pdf_path, records=None, batch_size=5):
    """Optional small print jobs, with all native vector content retained."""
    from pypdf import PdfReader,PdfWriter
    if batch_size<1:raise ValueError('Batch size must be positive')
    pdf_path=Path(pdf_path);downloads=[]
    with pdf_path.open('rb') as source:
        reader=PdfReader(source)
        if len(reader.pages)<=batch_size:return downloads
        for start in range(0,len(reader.pages),batch_size):
            end=min(start+batch_size,len(reader.pages))
            destination=pdf_path.with_name(f'{pdf_path.stem}_sheets_{start+1:04d}-{end:04d}.pdf')
            writer=PdfWriter()
            for index in range(start,end):writer.add_page(reader.pages[index])
            compact_pdf(writer);writer.write(destination);writer.close()
            if records is not None:
                with destination.open('rb') as stream:
                    batch=PdfReader(stream)
                    for page,record in zip(batch.pages,records[start:end],strict=True):_verify_page(page,record)
            downloads.append({'download':'/'+destination.name,'first_sheet':start+1,'last_sheet':end,'bytes':destination.stat().st_size})
    return downloads


def _exact_text_metrics(page):
    """Whether this Chromium places glyphs where the font does (see ROUNDED_LAYOUT_ZOOM)."""
    import font_metrics
    text,size='Instantaneous affable officer; Dexterity Saving Throw: DC 15 (6d6).',7
    page.set_content("<!DOCTYPE html><html><head><style>@import url('https://fonts.googleapis.com/css2?family=Open+Sans');"
                     "</style></head><body></body></html>",wait_until='load')
    expected=sum(font_metrics.REGULAR[character] for character in text)*size/font_metrics.UNITS_PER_EM
    return abs(page.evaluate(MEASURE_TEXT,['Open Sans',size,text])-expected)<0.05


def _unzoomed(layouts, zoom=LAYOUT_ZOOM):
    """Captured geometry in the sheet's own CSS pixels, whatever the layout zoom."""
    if zoom==1:
        return layouts
    def scale(values):
        return [round(value / zoom, 4) for value in values]
    for sheet in layouts:
        sheet['width'], sheet['height'] = scale([sheet['width'], sheet['height']])
        for card in sheet['cards']:
            card['bounds'] = scale(card['bounds'])
            card['elements'] = [scale(bounds) for bounds in card['elements']]
            card['lines'] = [scale(bounds) for bounds in card.get('lines', [])]
            if 'characters' in card:
                card['characters'] = [[item[0]] + scale(item[1:]) for item in card['characters']]
    return layouts


def _sheet_sources(files):
    """Where every sheet of the deck lives, in order: (file, sheet number within that file)."""
    from deck_output import split_document
    sources=[]
    for filename in files:
        count=len(split_document(Path(filename).read_text(encoding='utf-8'))[1])
        sources.extend([str(filename),index] for index in range(count))
    return sources


def _sheet_documents(sources):
    """One printable document per sheet, loaded as they are needed."""
    from deck_output import split_document
    current=None
    for filename,index in sources:
        if current is None or current[0]!=filename:
            current=(filename,split_document(Path(filename).read_text(encoding='utf-8')))
        head,sheets,tail=current[1]
        yield head+sheets[index]+tail


def _sheet_groups(job,size=PRINT_GROUP_SHEETS):
    """(sheet count, document) for every print call: up to `size` sheets that share a head."""
    from deck_output import split_document
    def sheets():
        if job.get('sources') is None:
            for document in job['documents']:
                head,parts,tail=split_document(document)
                for part in parts:yield head,tail,part
        else:
            current=None
            for filename,index in job['sources']:
                if current is None or current[0]!=filename:
                    current=(filename,split_document(Path(filename).read_text(encoding='utf-8')))
                head,parts,tail=current[1]
                yield head,tail,parts[index]
    group=[]
    for head,tail,part in sheets():
        if group and ((head,tail)!=group[0][:2] or len(group)==size):
            yield len(group),group[0][0]+''.join(item[2] for item in group)+group[0][1]
            group=[]
        group.append((head,tail,part))
    if group:
        yield len(group),group[0][0]+''.join(item[2] for item in group)+group[0][1]


def _answer_fonts(route):
    """Serve the bundled fonts to the sheet; nothing else leaves the page."""
    from render_assets import font_response
    answer=font_response(route.request.url)
    if answer:route.fulfill(status=200,content_type=answer[0],body=answer[1],headers={'Access-Control-Allow-Origin':'*'})
    else:route.abort()


def _without_fit_on_load(document):
    """The deck's script fits its cards as the page loads (for the viewer). The exporter fits them itself
    (FIT_CARDS, which calls the same function as window.fitCards, with the first guess), so the export page
    does not fit them twice: the sizes found are the same, a quarter of the time per sheet is saved."""
    return document.replace('window.onload = async function()','window.fitCards = async function()',1)


def _draw_sheets(page,count):
    """What pdf_draw.js writes for the page's sheets, or None when Chromium has to print them (see pdf_writer)."""
    from pdf_writer import RUN_SCRIPT,draw_script
    result=page.evaluate(RUN_SCRIPT)
    if result=='install':
        page.evaluate(draw_script());result=page.evaluate(RUN_SCRIPT)
    if result['unsupported'] or len(result['pages'])!=count:return None
    return result


def _render_sheets(job, progress=None):
    """Print a run of sheets with one Chromium, PRINT_GROUP_SHEETS sheets per print call.

    For every sheet: refit with the bundled fonts, refuse any overflowing
    card, check the 3x3 Letter layout, print, check that printing left the
    layout untouched, then join table fills. Text is checked on the merged
    file by _check_pages, once per page.
    """
    from playwright.sync_api import sync_playwright,Error as BrowserError
    from pypdf import PdfReader,PdfWriter
    from pdf_layout import CAPTURE_LAYOUT,CHECK_OVERFLOW,DECODE_MASKS,PRINT_SHEET_CSS,background_plates,validate_layout,text_signature
    from render_assets import font_response
    from pdf_fills import coalesce_native_fills
    from pdf_writer import Drawings,write_part
    sources=job.get('sources')
    evidence=Path(job['evidence_dir']) if job.get('evidence_dir') else None
    selected=job.get('evidence_sheets')
    verify=job.get('verify',VERIFY) or evidence is not None
    for attempt in range(2):
        try:
            with sync_playwright() as playwright:
                browser=playwright.chromium.launch(channel='chromium',headless=True)
                try:
                    version=browser.version
                    # The window stays one sheet in size: layout does not depend on it, and
                    # Chromium would otherwise paint a 55-megapixel frame for every sheet.
                    context=browser.new_context(viewport={'width':816,'height':1056},device_scale_factor=1)
                    page=context.new_page()
                    page.route('**/*',_answer_fonts)
                    page.emulate_media(media='screen')
                    exact=_exact_text_metrics(page)
                    zoom=LAYOUT_ZOOM if exact else ROUNDED_LAYOUT_ZOOM
                    writer=PdfWriter();records=[];backgrounds={};pending=0;parts=[];drawings=Drawings();drawn_sheets=0
                    def close_part():
                        nonlocal writer,pending
                        path=Path(job['pdf']) if not parts else Path(job['pdf']).with_name(f"{Path(job['pdf']).stem}-{len(parts):03d}.pdf")
                        compact_pdf(writer);writer.write(path);writer.close()
                        parts.append(str(path));writer=PdfWriter();pending=0
                    first=job['first_sheet']
                    for count,document in _sheet_groups(job,job.get('group_sheets',PRINT_GROUP_SHEETS)):
                        if job.get('owner') and not _pid_running(job['owner']):
                            raise RuntimeError('The export was stopped')
                        page.set_content(_without_fit_on_load(document),wait_until='load',timeout=120000)
                        page.add_style_tag(content=PRINT_SHEET_CSS+('html{zoom:%d}'%zoom if zoom!=1 else ''))
                        page.evaluate(FIT_CARDS)
                        overflow=page.evaluate(CHECK_OVERFLOW)
                        if overflow:raise ValueError('Card content overflows its rendered bounds: '+', '.join(overflow[:5]))
                        full=verify or first==1        # see VERIFY: the first print call's sheets are checked in full
                        if full:
                            before=_unzoomed(page.evaluate(CAPTURE_LAYOUT,False),zoom);validate_layout(before)
                            if len(before)!=count:raise ValueError('PDF sheet count differs from the fitted HTML')
                        if evidence:
                            evidence.mkdir(parents=True,exist_ok=True)
                            for index,layout in enumerate(_unzoomed(page.evaluate(CAPTURE_LAYOUT,True),zoom)):
                                (evidence/f"sheet-{first+index:04d}.layout.json").write_text(json.dumps(layout,ensure_ascii=False),encoding='utf-8')
                                if selected is None or first+index in selected:
                                    from PIL import Image
                                    shot=Image.open(io.BytesIO(page.locator('.page').nth(index).screenshot(animations='disabled',timeout=120000)))
                                    shot.resize((round(8.5*DPI),11*DPI),Image.LANCZOS).save(evidence/f"sheet-{first+index:04d}.png")
                        backgrounds.update(page.evaluate(RASTER_BACKGROUNDS,[backgrounds,background_plates(document)]))
                        # The sheets as pdf_draw.js writes them (see pdf_writer); Chromium prints what it cannot.
                        drawn=_draw_sheets(page,count) if DRAW and zoom==1 else None
                        if drawn is not None:
                            if pending:close_part()
                            path=Path(job['pdf']) if not parts else Path(job['pdf']).with_name(f"{Path(job['pdf']).stem}-{len(parts):03d}.pdf")
                            write_part(drawn,drawings,path);parts.append(str(path))
                            reader=PdfReader(path)
                        else:
                            page.evaluate(DECODE_MASKS)
                            buffer=page.pdf(format='Letter',print_background=True,prefer_css_page_size=True,
                                scale=1/zoom,margin={'top':'0','right':'0','bottom':'0','left':'0'},tagged=False,outline=False)
                            reader=PdfReader(io.BytesIO(buffer))
                        if full and before!=_unzoomed(page.evaluate(CAPTURE_LAYOUT,False),zoom):
                            raise ValueError('Printing changed the fitted HTML card layout')
                        if len(reader.pages)!=count:raise ValueError('PDF sheet count differs from the fitted HTML')
                        for index,printed in enumerate(reader.pages):
                            sheet=first+index
                            if tuple(map(float,printed.mediabox)) != (0.0,0.0,612.0,792.0):
                                raise ValueError('PDF sheet dimensions differ from Letter paper')
                            record={'sheet':sheet}
                            if full:
                                layout=before[index]
                                # Printing lays the sheet out again; the glyphs must be on the lines that were fitted and checked.
                                verify_positions(printed,layout,sheet)
                                record.update({'cards':len(layout['cards']),
                                    'text_signature':text_signature(''.join(card['text'] for card in layout['cards'])),
                                    'layout_sha256':hashlib.sha256(json.dumps(layout,sort_keys=True).encode()).hexdigest(),'layout_unchanged':True,
                                    # Preserve native provenance, then freeze the guarded fill union.
                                    'native_pdf_content_sha256':_content_hash(printed)})
                            if drawn is not None:
                                # Drawn sheets are their part as written: table fills are drawn whole, nothing to join.
                                drawn_sheets+=1;record['pdf_background_fill_joins']=0
                                if full:record['pdf_content_sha256']=record['native_pdf_content_sha256']
                                records.append(record);continue
                            writer.add_page(printed)
                            record['pdf_background_fill_joins']=coalesce_native_fills(writer.pages[-1],writer)
                            if full:record['pdf_content_sha256']=_content_hash(writer.pages[-1])
                            records.append(record);pending+=1
                            if pending>=PART_SHEETS:close_part()
                        first+=count
                        if progress:progress(len(records))
                    if pending or not parts:close_part()
                    return {'state':'complete','chromium':version,'exact_text_metrics':exact,'sheets':records,'parts':parts,'drawn_sheets':drawn_sheets}
                finally:
                    try:browser.close()
                    except BrowserError:pass
        except BrowserError:
            if attempt:raise


def _render_batch(job):
    """Print the sheets of one document; kept for callers and tests that have a single file."""
    return _render_sheets(dict(job,documents=[Path(job['document']).read_text(encoding='utf-8')]))


def _check_pages(job):
    """Check a run of pages of the merged PDF against the sheets that were printed."""
    from pypdf import PdfReader
    with open(job['pdf'],'rb') as stream:
        reader=PdfReader(stream)
        if len(reader.pages)!=job['total']:raise ValueError('Merged PDF sheet count changed')
        for index,record in zip(range(job['first_index'],job['last_index']),job['records'],strict=True):
            _verify_page(reader.pages[index],record)
    return {'state':'complete','pages':job['last_index']-job['first_index']}


def _launch_worker(mode,job_path):
    with job_path.with_suffix('.log').open('wb') as log:
        return subprocess.Popen([sys.executable,'-s',str(Path(__file__).resolve()),mode,str(job_path.resolve())],
            cwd=ROOT,stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))


def _stop_tree(process):
    """Stop a worker and the Chromium it started.

    Chromium inherits the worker's log file. Stopping only the worker leaves
    Chromium running for a moment with that file open, and on Windows an open
    file cannot be deleted, so the working folder would stay behind.
    """
    if os.name=='nt':
        subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                       creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if process.poll() is None:process.terminate()


def _remove_work(work):
    """Delete the working folder, allowing a few seconds for stopped processes to let go of their files."""
    deadline=time.monotonic()+10
    while True:
        shutil.rmtree(work,ignore_errors=True)
        if not work.exists() or time.monotonic()>deadline:return
        time.sleep(0.2)


def _ranges(total,parts):
    """Split range(total) into `parts` contiguous runs of nearly equal length."""
    size,extra=divmod(total,parts);start=0;runs=[]
    for index in range(parts):
        end=start+size+(index<extra)
        if end>start:runs.append((start,end))
        start=end
    return runs


def _run_workers(mode,jobs,stall_seconds,tick=None):
    """Run worker processes to completion; stop them all if one fails or stalls."""
    processes={index:_launch_worker(mode,path) for index,(path,_) in enumerate(jobs)}
    seen={index:(-1,time.monotonic()) for index in processes};results={}
    try:
        while processes:
            for index,process in list(processes.items()):
                path,config=jobs[index]
                code=process.poll()
                done=_progress(config)
                if done!=seen[index][0]:seen[index]=(done,time.monotonic())
                if code is None:
                    if time.monotonic()-seen[index][1]>stall_seconds:
                        raise TimeoutError('PDF rendering timed out; start a new export to retry.')
                    continue
                result_path=Path(config['result'])
                result=json.loads(result_path.read_text(encoding='utf-8')) if result_path.exists() else {'state':'failed','error':'PDF worker stopped unexpectedly. '+_log_tail(path)}
                if code or result['state']!='complete':raise ValueError(result.get('error') or 'PDF worker failed')
                results[index]=result;del processes[index]
            if tick:tick(sum(_progress(config) for _,config in jobs))
            if processes:time.sleep(0.1)
        return [results[index] for index in range(len(jobs))]
    finally:
        for process in processes.values():
            if process.poll() is None:_stop_tree(process)
        for process in processes.values():
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill();process.wait(timeout=10)


def _progress(config):
    try:return int(Path(config['progress']).read_text(encoding='ascii') or 0)
    except (OSError,ValueError,KeyError):return 0


def _log_tail(job_path,limit=600):
    try:return Path(job_path).with_suffix('.log').read_text(encoding='utf-8',errors='replace')[-limit:].strip()
    except OSError:return ''


def render_pdf(files, output, progress=None, evidence_dir=None, evidence_sheets=None, max_workers=None, batch_timeout_seconds=300,
               verify=None, paper='Letter'):
    verify=(VERIFY if verify is None else verify) or evidence_dir is not None
    if max_workers is None:max_workers=min(MAX_WORKERS,max(1,(os.cpu_count() or 2)//2))
    if not 1<=max_workers<=MAX_WORKERS:raise ValueError(f'Choose between one and {MAX_WORKERS} PDF workers')
    if batch_timeout_seconds<=0:raise ValueError('PDF batch timeout must be positive')
    started=time.monotonic();output=Path(output);files=[str(Path(f).resolve()) for f in files]
    sources=_sheet_sources(files);total=len(sources)
    if not total:raise ValueError('Deck has no sheets')
    remove_stale_work(output.parent)
    work=output.parent/(WORK_PREFIX+uuid.uuid4().hex);work.mkdir()
    (work/'pid').write_text(str(os.getpid()),encoding='ascii')
    timing={}
    def update(phase,done):
        if progress:progress({'state':'rendering','phase':phase,'completed_sheets':done,'total_sheets':total})
    try:
        update('rendering',0)
        jobs=[]
        for index,(first,last) in enumerate(_ranges(total,min(max_workers,total))):
            config={'sources':sources[first:last],'first_sheet':first+1,'owner':os.getpid(),
                'pdf':str(work/f'part-{index:02d}.pdf'),'result':str(work/f'part-{index:02d}.result.json'),
                'progress':str(work/f'part-{index:02d}.progress'),
                'evidence_dir':str(Path(evidence_dir).resolve()) if evidence_dir else None,
                'evidence_sheets':sorted(evidence_sheets) if evidence_sheets is not None else None,'verify':verify}
            path=work/f'part-{index:02d}.job.json';_write_json(path,config);jobs.append((path,config))
        results=_run_workers('--sheets',jobs,batch_timeout_seconds,lambda done:update('rendering',done))
        records=[record for result in results for record in result['sheets']]
        if [r['sheet'] for r in records]!=list(range(1,total+1)):raise ValueError('Rendered PDF sheet sequence changed')
        timing['render_seconds']=round(time.monotonic()-started,2);mark=time.monotonic()
        update('assembling',total);temporary=work/'complete.pdf'
        parts=[part for result,(_,config) in zip(results,jobs) for part in result.get('parts',[config['pdf']])]
        if _merge_parts(parts,temporary)!=total:raise ValueError('Merged PDF sheet count changed')
        timing['merge_seconds']=round(time.monotonic()-mark,2);mark=time.monotonic()
        if verify:
            # Every page of the merged file against the sheet it was printed from (see VERIFY).
            checks=[]
            for index,(first,last) in enumerate(_ranges(total,min(max_workers,max(1,total//8)))):
                config={'pdf':str(temporary),'total':total,'first_index':first,'last_index':last,'records':records[first:last],
                    'result':str(work/f'check-{index:02d}.result.json')}
                path=work/f'check-{index:02d}.job.json';_write_json(path,config);checks.append((path,config))
            _run_workers('--check',checks,batch_timeout_seconds)
        timing['check_seconds']=round(time.monotonic()-mark,2)
        set_paper(temporary,paper)          # checked on Letter; A4 only changes each page's box
        os.replace(temporary,output)
        result={'state':'complete','completed_sheets':total,'total_sheets':total,'download':'/'+output.name,
            'format':'native-vector','searchable_text':True,'layout_verified':verify,'text_verified':verify,
            'pixel_identical':False,'chromium':results[0]['chromium'],
            'exact_text_metrics':all(result.get('exact_text_metrics',True) for result in results),'seconds':round(time.monotonic()-started,2),
            'bytes':output.stat().st_size,'sheets':records,'render_workers':len(jobs),
            'drawn_sheets':sum(result.get('drawn_sheets',0) for result in results),**timing}
        _write_json(output.with_suffix('.verification.json'),result)
        if progress:progress({k:v for k,v in result.items() if k!='sheets'})
        return result
    finally:
        # Finished, failed or interrupted: the working folder never outlives the export.
        _remove_work(work)


def _run_job(path):
    job=json.loads(Path(path).read_text(encoding='utf-8'))
    try:
        render_pdf(job['files'],job['output'],progress=lambda value:_write_json(job['status'],value),paper=job.get('paper','Letter'))
    except Exception as exc:
        message=str(exc)
        if 'Executable doesn' in message or 'No module named' in message:
            message='PDF renderer is missing. Run install.bat to install the pinned renderer. '+message
        _write_json(job['status'],{'state':'failed','error':message})
        raise
    finally:
        # The deck snapshot was only needed while rendering.
        for snapshot in job['files']:
            Path(snapshot).unlink(missing_ok=True)


def _worker_main(mode,path):
    job=json.loads(Path(path).read_text(encoding='utf-8'))
    try:
        if mode=='--sheets':
            report=lambda done:Path(job['progress']).write_text(str(done),encoding='ascii')
            _write_json(job['result'],_render_sheets(job,report))
        else:
            _write_json(job['result'],_check_pages(job))
    except Exception as exc:
        _write_json(job['result'],{'state':'failed','error':str(exc)})
        raise


if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--job':_run_job(sys.argv[2])
    elif len(sys.argv)==3 and sys.argv[1] in ('--sheets','--check'):_worker_main(sys.argv[1],sys.argv[2])
