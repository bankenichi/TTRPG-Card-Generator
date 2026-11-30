import json
from pathlib import Path
import tempfile
import unittest

from source_labels import apply_source_labels,load_source_labels


class SourceLabelTest(unittest.TestCase):
    labels={'xua2022clericandrevisedspecies':{'code':'XUA2022ClericAndRevisedSpecies','label':'XUA22CRS','full':'Unearthed Arcana 2022: The Cleric and Revised Species'}}
    def test_source_book_title_takes_precedence_over_embedded_adventure(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'data').mkdir()
            (root/'data/books.json').write_text(json.dumps({'book':[{'source':'MOT','name':'Mythic Odysseys of Theros'}]}),encoding='utf-8')
            (root/'data/adventures.json').write_text(json.dumps({'adventure':[{'source':'MOT','name':'Theros: No Silent Secret'}]}),encoding='utf-8')
            self.assertEqual(load_source_labels(root)['mot']['full'],'Mythic Odysseys of Theros')

    def test_rewrites_only_source_span_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp,'deck.html')
            body='<div class="content-inner"><p>A &amp; B <i>formatted</i>.</p><table><tr><td>1d4 + 2</td></tr></table></div>'
            html='<!DOCTYPE html><html><body><div class="meta"><span>Adventuring Gear</span><span style="font-style: italic;">XUA2022CLERICANDREVISEDSPECIES p.23</span></div>'+body+'<script>if(a < b) run();</script></body></html>'
            path.write_text(html,encoding='utf-8');result=apply_source_labels(path,self.labels)
            updated=path.read_text(encoding='utf-8')
            self.assertEqual(result['changed_labels'],1);self.assertIn('>XUA22CRS p.23</span>',updated)
            self.assertIn('title="Unearthed Arcana 2022: The Cleric and Revised Species [XUA2022ClericAndRevisedSpecies]"',updated)
            self.assertIn(body,updated);self.assertIn('<script>if(a < b) run();</script>',updated)
            apply_source_labels(path,self.labels);self.assertEqual(path.read_text(encoding='utf-8'),updated)

    def test_a_bare_ampersand_is_kept_as_written(self):
        # An HTML parser reads "&D" in "D&D community" as a reference and wrote it back as "&D;", which the
        # card then showed: "D&D; community". Outside the source line the text is kept; inside it, "&amp;".
        from source_labels import label_sources
        body='<div class="content-inner"><p>Thanks to the D&D community, R&amp;D &copy; &#169;.</p></div>'
        html=('<!DOCTYPE html><html><body><div class="meta"><span>Tools & Kits</span><span style="font-style: italic;">'
              'XUA2022CLERICANDREVISEDSPECIES p.23</span></div>'+body+'<script>if(a && b) run();</script></body></html>')
        updated,result=label_sources(html,self.labels)
        self.assertEqual(result['changed_labels'],1)
        self.assertIn(body,updated);self.assertNotIn('D&D;',updated)
        self.assertIn('<span>Tools &amp; Kits</span>',updated);self.assertIn('<script>if(a && b) run();</script>',updated)

    def test_index_entries_outside_their_folder_are_skipped(self):
        # Labels are cosmetic: one bad index path must not stop every deck from generating.
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'homebrew').mkdir();(root/'outside.json').write_text('{}',encoding='utf-8')
            (root/'homebrew/good.json').write_text(json.dumps({'_meta':{'sources':[{'json':'HB','abbreviation':'HB','full':'Home Book'}]}}),encoding='utf-8')
            (root/'homebrew/index.json').write_text(json.dumps({'toImport':['../outside.json','good.json']}),encoding='utf-8')
            self.assertEqual(load_source_labels(root)['hb']['full'],'Home Book')

    def test_unknown_sources_remain_verbatim(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp,'deck.html');html='<div class="meta"><span style="font-style: italic;">CUSTOM p.4</span></div>'
            path.write_text(html,encoding='utf-8');apply_source_labels(path,self.labels)
            self.assertEqual(path.read_text(encoding='utf-8'),html)

    def test_metadata_is_escaped(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp,'deck.html');path.write_text('<div class="meta"><span style="font-style: italic;">BAD</span></div>',encoding='utf-8')
            apply_source_labels(path,{'bad':{'code':'BAD','label':'<img src=x onerror=alert(1)>','full':'" onmouseover="alert(1)'}})
            html=path.read_text(encoding='utf-8');self.assertNotIn('<img',html);self.assertIn('&lt;img',html)
            self.assertNotIn('title="" onmouseover=',html)

    def test_reads_provided_abbreviation_and_blocks_index_escape(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);folder=root/'prerelease';folder.mkdir()
            (folder/'index.json').write_text(json.dumps({'toImport':['source.json']}),encoding='utf-8')
            (folder/'source.json').write_text(json.dumps({'_meta':{'sources':[{'json':'XUA2022ClericAndRevisedSpecies','abbreviation':'XUA22CRS','full':'Cleric and Revised Species'}]}}),encoding='utf-8')
            self.assertEqual(load_source_labels(root)['xua2022clericandrevisedspecies']['label'],'XUA22CRS')
            (root/'outside.json').write_text(json.dumps({'_meta':{'sources':[{'json':'OUT','abbreviation':'OUT','full':'Outside'}]}}),encoding='utf-8')
            (folder/'index.json').write_text(json.dumps({'toImport':['../outside.json']}),encoding='utf-8')
            self.assertNotIn('out',load_source_labels(root))


if __name__=='__main__':unittest.main()
