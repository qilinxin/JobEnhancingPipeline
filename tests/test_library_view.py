"""Verify the live layout escapes posting data and preserves real status forms."""
import unittest
from datetime import date,datetime,timezone
from decimal import Decimal
from unittest.mock import patch
from web.library_view import render_library


class LibraryViewTests(unittest.TestCase):
    def row(self):
        return dict(id=42,title='Engineer <script>alert(1)</script>',company='A & B',location='Sydney (Hybrid)',city='Sydney',canonical_url='https://www.seek.com.au/job/123',display_score=Decimal('82.22'),delivery_reviewed_at=datetime.now(timezone.utc),reviewed_delivery_model='Client delivery',key_technologies=['Java','<img src=x>'],captured_at=datetime.now(timezone.utc),applied_at=None,excluded_at=None)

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
        yeeyi=dict(self.row(),id=43,title='招聘 Java 开发',canonical_url='https://www.yeeyi.com/classified-advertisement/au/sydney/jobs/1/')
        today=dict(self.row(),id=44,title='IT support招聘',canonical_url='https://www.sydneytoday.com/job_information/2')
        dates=[{'day':date(2026,11,22),'total':3}]
        everything=render_library([seek,yeeyi,today],dates,date(2026,11,23))
        self.assertEqual(everything.count('<article class="jobrow"'),3)
        self.assertIn('<a href="/?date=2026-11-23" title="Every source" aria-current=page>All <small>3</small></a>',everything)
        self.assertIn('<a href="/?date=2026-11-23&amp;sources=english" title="English job boards">English <small>1</small></a>',everything)
        self.assertIn('<a href="/?date=2026-11-23&amp;sources=chinese" title="Chinese community boards">Chinese <small>2</small></a>',everything)
        chinese=render_library([seek,yeeyi,today],dates,date(2026,11,23),sources_shown='chinese')
        self.assertEqual(chinese.count('<article class="jobrow"'),2)
        self.assertNotIn('data-source="SEEK"',chinese)
        self.assertIn('sources=chinese" title="Chinese community boards" aria-current=page>Chinese <small>2</small></a>',chinese)
        self.assertIn('<strong>2</strong><span>roles</span>',chinese)
        self.assertIn('<option>Yeeyi</option>',chinese)
        self.assertNotIn('<option>SEEK</option>',chinese)
        # Date links, the search form and the status forms stay in the chosen group.
        self.assertIn('href="/?date=2026-11-22&amp;sources=chinese"',chinese)
        self.assertEqual(chinese.count('<input type="hidden" name="sources" value="chinese">'),5)
        english=render_library([seek,yeeyi,today],dates,date(2026,11,23),sources_shown='english',keyword='Java')
        self.assertEqual(english.count('<article class="jobrow"'),1)
        self.assertIn('<a href="/?q=Java&amp;sources=chinese" title="Chinese community boards">Chinese <small>2</small></a>',english)
        self.assertEqual(render_library([seek,yeeyi],dates,date(2026,11,23),sources_shown='<x>').count('<article class="jobrow"'),2)
        self.assertNotIn('sourcegroups',render_library([dict(seek,sample_slug='a')],[],date(2026,11,23),demo=True,sources_shown='chinese'))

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
