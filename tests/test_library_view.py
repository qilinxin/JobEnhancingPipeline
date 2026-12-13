"""Verify the live layout escapes posting data and preserves real status forms."""
import unittest
from datetime import date,datetime,timezone
from decimal import Decimal
from unittest.mock import patch
from web.library_view import render_library


class LibraryViewTests(unittest.TestCase):
    def row(self):
        return dict(id=42,title='Engineer <script>alert(1)</script>',company='A & B',location='Sydney (Hybrid)',city='Sydney',canonical_url='https://www.seek.com.au/job/123',source='SEEK',source_language='english',display_score=Decimal('82.22'),delivery_reviewed_at=datetime.now(timezone.utc),reviewed_delivery_model='Client delivery',key_technologies=['Java','<img src=x>'],captured_at=datetime.now(timezone.utc),applied_at=None,excluded_at=None)

    @patch('web.library_view.document_file', return_value=None)
    def test_posting_content_is_escaped_and_forms_keep_search(self,_):
        result=render_library([self.row()],[{'day':date(2026,11,23),'total':1}],date(2026,11,23),keyword='Java "API"')
        self.assertIn('Engineer &lt;script&gt;',result)
        self.assertNotIn('<img src=x>',result)
        self.assertIn('82.22',result)
        self.assertIn('Outsourced',result)
        self.assertIn('action="/applied" method="post"',result)
        self.assertIn('name="capture_id" value="42"',result)
        self.assertIn('name="q" value="Java &quot;API&quot;"',result)
        self.assertIn('Documents not generated',result)
        self.assertIn('src="/library.js"',result)
        self.assertNotIn('<style>',result)
        self.assertNotIn('style="width:',result)

    @patch('web.library_view.document_file', return_value=None)
    def test_card_shows_level_pay_and_the_citizenship_flag(self,_):
        row=self.row();row.update(title='Senior Java Engineer',description='Salary: $140,000 - $160,000 + super.',citizenship_pr_required=True)
        result=render_library([row],[],date(2026,11,23))
        for fact in ('<span class="fact">Senior</span>','<span class="fact">$140k–$160k</span>','<span class="fact flag">Citizenship or PR required</span>'):
            self.assertIn(fact,result)
        self.assertNotIn('class="fact',render_library([self.row()],[],date(2026,11,23)))

    @patch('web.library_view.document_file', return_value=None)
    def test_the_list_splits_into_english_and_chinese_sources(self,_):
        seek=self.row()
        yeeyi=dict(self.row(),id=43,title='招聘 Java 开发',source='Yeeyi',source_language='chinese')
        today=dict(self.row(),id=44,title='IT support招聘',source='Sydney Today',source_language='chinese')
        dates=[{'day':date(2026,11,22),'total':3}]
        sources=[('SEEK','english'),('LinkedIn','english'),('Yeeyi','chinese'),('Sydney Today','chinese')]
        everything=render_library([seek,yeeyi,today],dates,date(2026,11,23),sources=sources)
        self.assertEqual(everything.count('<article class="jobrow"'),3)
        self.assertIn('<a href="/?date=2026-11-23" title="Every source" aria-current=page>All <small>3</small></a>',everything)
        self.assertIn('<a href="/?date=2026-11-23&amp;sources=english" title="English job boards">English <small>1</small></a>',everything)
        self.assertIn('<a href="/?date=2026-11-23&amp;sources=chinese" title="Chinese community boards">Chinese <small>2</small></a>',everything)
        self.assertIn('<option>SEEK</option><option>LinkedIn</option><option>Yeeyi</option><option>Sydney Today</option>',everything)
        # The query hands over one language's rows with the counts of both.
        counts={'english':1,'chinese':2}
        chinese=render_library([yeeyi,today],dates,date(2026,11,23),sources_shown='chinese',sources=sources,source_counts=counts)
        self.assertEqual(chinese.count('<article class="jobrow"'),2)
        self.assertIn('data-source="Sydney Today"',chinese)
        self.assertIn('>All <small>3</small></a>',chinese)
        self.assertIn('sources=chinese" title="Chinese community boards" aria-current=page>Chinese <small>2</small></a>',chinese)
        self.assertIn('<strong>2</strong><span>roles</span>',chinese)
        self.assertIn('<option>Yeeyi</option><option>Sydney Today</option></select>',chinese)
        self.assertNotIn('<option>SEEK</option>',chinese)
        # Date links, the search form and the status forms stay in the chosen language.
        self.assertIn('href="/?date=2026-11-22&amp;sources=chinese"',chinese)
        self.assertEqual(chinese.count('<input type="hidden" name="sources" value="chinese">'),5)
        english=render_library([seek],dates,date(2026,11,23),sources_shown='english',keyword='Java',sources=sources,source_counts=counts)
        self.assertEqual(english.count('<article class="jobrow"'),1)
        self.assertIn('<a href="/?q=Java&amp;sources=chinese" title="Chinese community boards">Chinese <small>2</small></a>',english)
        self.assertIn(' aria-current=page>All <small>2</small>',render_library([seek,yeeyi],dates,date(2026,11,23),sources_shown='<x>'))
        sample=render_library([dict(seek,sample_slug='a')],[],date(2026,11,23),demo=True,sources_shown='chinese')
        self.assertNotIn('sourcegroups',sample)
        self.assertIn('<option>Sample</option>',sample)

    @patch('web.library_view.document_file', return_value=None)
    def test_empty_view_and_actual_status(self,_):
        result=render_library([],[],date(2026,11,23))
        self.assertIn('No jobs match this view',result)
        row=self.row();row.update(applied_at=datetime.now(timezone.utc),excluded_at=datetime.now(timezone.utc),display_score=None)
        result=render_library([row],[],date(2026,11,23),show_excluded=True)
        self.assertIn('Undo applied',result)
        self.assertIn('Restore',result)
        self.assertIn('PENDING',result)
        self.assertIn('Excluded jobs',result)


if __name__=='__main__':
    unittest.main()
