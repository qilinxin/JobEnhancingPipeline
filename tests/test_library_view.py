"""Verify the live layout escapes posting data and preserves real status forms."""
import unittest
from datetime import date,datetime,timezone
from decimal import Decimal
from unittest.mock import patch
from storage.visibility import SYDNEY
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
    def test_the_list_can_cover_the_last_three_or_seven_days(self,_):
        dates=[{'day':date(2026,12,day),'total':2} for day in (13,12,7,6)]
        single=render_library([self.row()],dates,date(2026,12,13))
        self.assertIn('<span class="daylabel">Sunday, 13 December 2026</span>',single)
        self.assertIn('<a href="/?date=2026-12-13" title="This capture day" aria-current=page>1 day</a>',single)
        self.assertIn('<a href="/?date=2026-12-13&amp;days=7" title="The 7 days up to this date">7 days</a>',single)
        self.assertNotIn('name="days"',single)
        week=render_library([self.row()],dates,date(2026,12,13),days='7',sources_shown='chinese')
        self.assertIn('<span class="daylabel">7 – 13 December 2026</span>',week)
        self.assertIn('days=7&amp;sources=chinese" title="The 7 days up to this date" aria-current=page>7 days</a>',week)
        # Days inside the range are marked, and links keep the range and the language.
        self.assertIn('<a class="day active" href="/?date=2026-12-13&amp;days=7&amp;sources=chinese"',week)
        self.assertIn('<a class="day inrange" href="/?date=2026-12-12&amp;days=7&amp;sources=chinese"',week)
        self.assertIn('<a class="day inrange" href="/?date=2026-12-07&amp;days=7',week)
        self.assertIn('<a class="day" href="/?date=2026-12-06&amp;days=7',week)
        self.assertIn('<input type="hidden" name="date" value="2026-12-13"><input type="hidden" name="days" value="7">',week)
        self.assertIn(f'<span>{self.row()["captured_at"].astimezone(SYDNEY):%d %b %Y}</span>',week)
        self.assertIn('<span class="daylabel">29 November – 1 December 2026</span>',render_library([],dates,date(2026,12,1),days=3))
        self.assertIn('<span class="daylabel">30 December 2026 – 1 January 2027</span>',render_library([],dates,date(2027,1,1),days=3))
        for value in ('2','-7','x',None):
            self.assertIn('aria-current=page>1 day</a>',render_library([],dates,date(2026,12,13),days=value))
        self.assertNotIn('class="sourcegroups ranges"',render_library([self.row()],dates,date(2026,12,13),keyword='Java',days=7))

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
