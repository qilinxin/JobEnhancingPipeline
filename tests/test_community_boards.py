"""Community job boards: screening rules, page parsing, polite reading and the shared collection loop."""
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from collector.community import collect, discuz, sydneytoday, yeeyi
from collector.community.memory import LeftOut
from collector.community.fetch import (Blocked, FailureBudget, FetchError, HostRules, NotAllowed, decode,
                                       in_visit_window, parse_visit_time)
from collector.community.screening import (PR_NOTE, Rejected, contacts_in, description_with_details,
                                           is_technology_role, normalize_phone, rejection_reason,
                                           requires_permanent_residency)
from collector.community.text import SYDNEY, forum_date, html_to_text, updated_at
from collector.job_boards import source_for_url
from workflow import daily_pipeline, scheduler


def yeeyi_page(props):
    return f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps({"props": {"pageProps": props}})}</script></html>'


def yeeyi_list(*posts):
    return yeeyi_page({"pageData": [
        {"tid": tid, "subject": title, "position_id": position, "refresh": int(refreshed.timestamp()), "iftopad": pinned}
        for tid, title, position, refreshed, pinned in posts]})


def yeeyi_posting(title="招聘 Java 后端开发工程师", body="负责 Spring Boot 服务开发。<br>邮箱 hr@example.com", **facts):
    rows = {"公司名称": "Example Tech", "工作地点": "Chatswood, NSW 2067", "职位名称": "后端开发",
            "招聘类型": "全职", "签证要求": "不限", "工资待遇": "面议", **facts}
    return yeeyi_page({"houseRentDetails": {"threadInfo": {
        "section_2": {"tid": 9, "subject": title, "dateline": 1796000000, "tel": 412345678},
        "section_3": [[name, value] for name, value in rows.items()],
        "section_4": {"message": body},
        "section_5": [["姓名", "Lee"], ["电话", "0400000000"], ["微信", "example_wx"]],
    }}})


class Pages:
    """A reader that serves prepared pages and records what was asked for."""

    def __init__(self, pages):
        self.pages = pages
        self.requested = []

    def get(self, url):
        self.requested.append(url)
        page = self.pages[url]
        if isinstance(page, Exception):
            raise page
        return page


class ScreeningTests(unittest.TestCase):
    def test_technology_roles_are_recognised_in_chinese_and_english(self):
        for title in ("招聘java开发", "物联网全栈工程师", "悉尼招聘IT Helpdesk", "Senior Backend Engineer",
                      "数据分析师（全职）", "诚聘 ICT 支持"):
            self.assertTrue(is_technology_role(title), title)
        for title in ("餐馆招聘服务员", "会计助理", "Kingsford WY Gaming 网管招聘", "Is it a good fit? 招销售"):
            self.assertFalse(is_technology_role(title), title)
        self.assertTrue(is_technology_role("诚聘英才", "web前端开发/网站开发"))

    def test_posts_that_are_not_job_ads_are_left_out(self):
        self.assertEqual(rejection_reason("【全澳求职】两年经验IT硕士"), "job seeker's post")
        self.assertEqual(rejection_reason("IT 毕业生招聘", "名企内推，简历修改，保offer"), "training or placement advertisement")
        self.assertEqual(rejection_reason("跨境电商客服 居家办公"), "likely scam")
        self.assertEqual(rejection_reason("软件销售", "足不出户，无门槛，日结"), "likely scam")
        self.assertIsNone(rejection_reason("AI应用开发工程师", "负责语音 AI 产品的后端开发，可居家办公一天。"))
        self.assertEqual(rejection_reason("大型跨国IT公司招聘", "毕业生软件开发工程师", "AP Career"), "training or placement advertisement")
        self.assertIsNone(rejection_reason("Java 开发", "后端开发", "Careful Software Pty Ltd"))

    def test_contacts_are_read_from_the_body(self):
        found = contacts_in("电话 0412 345 678 或 +61 412 345 678，微信：good_dev01，邮箱 hr@example.com.")
        self.assertEqual(found, {"emails": ["hr@example.com"], "phones": ["0412345678"], "wechats": ["good_dev01"]})
        self.assertEqual(normalize_phone(412345678), "0412345678")
        self.assertEqual(normalize_phone("0400000000"), "")

    def test_listing_details_follow_the_body_and_state_a_pr_requirement_in_english(self):
        self.assertTrue(requires_permanent_residency("PR"))
        self.assertTrue(requires_permanent_residency("永居签证,公民"))
        self.assertFalse(requires_permanent_residency("工作签证,永居签证"))
        self.assertTrue(requires_permanent_residency("", "仅限PR或公民"))
        self.assertFalse(requires_permanent_residency("", "签证不限，PR 优先考虑不是必须"))
        text = description_with_details("正文", (("Pay", "面议"), ("Phone", "")), pr_required=True)
        self.assertEqual(text, f"正文\n\nListing details\nPay: 面议\nWork rights: {PR_NOTE}")
        self.assertEqual(description_with_details(" 正文 "), "正文")


class TextTests(unittest.TestCase):
    def test_html_becomes_lines(self):
        self.assertEqual(html_to_text("<p>第一行\n继续</p><script>x()</script>第二行<br>&amp; 第三行"), "第一行 继续\n第二行\n& 第三行")

    def test_dates_and_ages(self):
        self.assertEqual(forum_date("2026-3-3 15:18"), datetime(2026, 3, 3, 15, 18, tzinfo=SYDNEY))
        self.assertEqual(forum_date("7-12-2026"), datetime(2026, 12, 7, tzinfo=SYDNEY))
        now = datetime(2026, 12, 13, 12, 0, tzinfo=SYDNEY)
        self.assertEqual(updated_at("17小时前更新", now), now - timedelta(hours=17))
        self.assertEqual(updated_at("1个月前更新", now), now - timedelta(days=30))
        self.assertEqual(updated_at("2026-10-06更新", now), datetime(2026, 10, 6, tzinfo=SYDNEY))
        self.assertIsNone(updated_at("", now))


class FetchRuleTests(unittest.TestCase):
    def test_visit_time_is_read_in_utc_and_may_cross_midnight(self):
        window = parse_visit_time("User-agent: *\nVisit-time: 1400-2200\n")
        self.assertEqual(window, (840, 1320))
        self.assertTrue(in_visit_window(window, datetime(2026, 12, 13, 15, 0, tzinfo=timezone.utc)))
        self.assertFalse(in_visit_window(window, datetime(2026, 12, 13, 1, 0, tzinfo=timezone.utc)))
        self.assertTrue(in_visit_window((1320, 120), datetime(2026, 12, 13, 1, 0, tzinfo=timezone.utc)))
        self.assertTrue(in_visit_window(None))

    def test_robots_rules_set_the_delay_and_refuse_disallowed_pages(self):
        rules = HostRules("User-agent: *\nCrawl-delay: 5\nDisallow: /private/\nVisit-time: 1400-2200\n")
        self.assertEqual(rules.delay, 5)
        inside = datetime(2026, 12, 13, 15, 0, tzinfo=timezone.utc)
        rules.check("https://example.com/jobs", inside)
        with self.assertRaises(NotAllowed):
            rules.check("https://example.com/private/1", inside)
        with self.assertRaisesRegex(NotAllowed, "UTC 14:00-22:00"):
            rules.check("https://example.com/jobs", datetime(2026, 12, 13, 2, 0, tzinfo=timezone.utc))
        self.assertEqual(HostRules(None).delay, 2.5)

    def test_a_named_crawler_ban_is_not_ours_to_ignore(self):
        rules = HostRules("User-agent: job-posting-reader\nDisallow: /\n")
        with self.assertRaises(NotAllowed):
            rules.check("https://example.com/jobs")

    def test_gbk_pages_decode(self):
        self.assertEqual(decode("招聘".encode("gbk"), "text/html; charset=gbk"), "招聘")
        self.assertEqual(decode('<meta charset="gb2312">'.encode() + "招聘".encode("gbk"), None)[-2:], "招聘")

    def test_failures_in_a_row_stop_a_board_and_access_errors_stop_it_at_once(self):
        budget = FailureBudget(limit=2)
        budget.failed(FetchError("timeout"))
        budget.ok()
        budget.failed(FetchError("timeout"))
        with self.assertRaises(FetchError):
            budget.failed(FetchError("timeout"))
        with self.assertRaises(Blocked):
            FailureBudget().failed(Blocked("HTTP 403"))


class YeeyiTests(unittest.TestCase):
    def test_listing_keeps_recent_technology_posts_and_stops_at_an_old_page(self):
        now = datetime.now(SYDNEY)
        recent, old = now - timedelta(days=1), now - timedelta(days=40)
        pages = Pages({
            yeeyi.list_url("sydney", 1): yeeyi_list(
                (1, "置顶广告：餐馆转让", "0", old, "1"), (2, "招聘java开发", "0", recent, "0"),
                (3, "餐馆招聘服务员", "26", recent, "0"), (4, "诚聘英才", "42", recent, "0")),
            yeeyi.list_url("sydney", 2): yeeyi_list((5, "招聘 Python 工程师", "0", old, "0")),
        })
        found = list(yeeyi.listing(pages, {"cities": ["sydney"], "max_age_days": 7}))
        self.assertEqual([item["url"] for item in found], [yeeyi.posting_url("sydney", "2"), yeeyi.posting_url("sydney", "4")])
        self.assertEqual(pages.requested, [yeeyi.list_url("sydney", 1), yeeyi.list_url("sydney", 2)])
        capped = Pages(pages.pages)
        list(yeeyi.listing(capped, {"cities": ["sydney"], "max_age_days": 7, "max_pages": 1}))
        self.assertEqual(capped.requested, [yeeyi.list_url("sydney", 1)])

    def test_posting_becomes_a_capture_record_with_contacts(self):
        candidate = {"url": yeeyi.posting_url("sydney", "9"), "title": "招聘", "city": "sydney"}
        record = yeeyi.read(Pages({candidate["url"]: yeeyi_posting()}), candidate)
        self.assertEqual(record["title"], "招聘 Java 后端开发工程师")
        self.assertEqual(record["company"], "Example Tech")
        self.assertEqual(record["location"], "Sydney, NSW (Chatswood)")
        self.assertEqual(record["salary_text"], "面议")
        self.assertTrue(record["description"].startswith("负责 Spring Boot 服务开发。\n邮箱 hr@example.com"))
        for line in ("Position: 后端开发", "Job type: 全职", "Contact: Lee", "Phone: 0412345678",
                     "WeChat: example_wx", "Email: hr@example.com"):
            self.assertIn(line, record["description"])
        self.assertNotIn("Visa requirement", record["description"])
        self.assertNotIn("0400000000", record["description"])
        self.assertIsNotNone(datetime.fromisoformat(record["posted_at"]).utcoffset())
        self.assertIsNotNone(datetime.fromisoformat(record["captured_at"]).utcoffset())

    def test_posts_that_fail_the_checks_are_rejected(self):
        candidate = {"url": yeeyi.posting_url("sydney", "9"), "title": "招聘", "city": "sydney"}
        cases = {
            "not a technology role": yeeyi_posting(title="诚聘英才", **{"职位名称": "销售"}),
            "job seeker's post": yeeyi_posting(title="求职：Java 开发"),
            "the post was deleted": yeeyi_page({"houseRentDetails": {}}),
        }
        for reason, page in cases.items():
            with self.assertRaisesRegex(Rejected, reason):
                yeeyi.read(Pages({candidate["url"]: page}), candidate)

    def test_a_pr_requirement_is_stated_for_the_citizenship_rule(self):
        candidate = {"url": yeeyi.posting_url("sydney", "9"), "title": "招聘", "city": "sydney"}
        record = yeeyi.read(Pages({candidate["url"]: yeeyi_posting(**{"签证要求": "PR"})}), candidate)
        self.assertIn(f"Work rights: {PR_NOTE}", record["description"])


THREAD_LIST = """
<tbody id="stickthread_1"><tr><th><a href="x" class="s xst">版规</a></th>
<td class="by"><cite><a>admin</a></cite><em><span>2020-1-1</span></em></td></tr></tbody>
<tbody id="normalthread_22"><tr><th><em>[<a href="t">NSW</a>]</em> <a href="x" class="s xst">Sydney 招聘 Java &amp; Spring 开发</a></th>
<td class="by"><cite><a>poster</a></cite><em><span title="{recent}">昨天</span></em></td>
<td class="by"><cite><a>other</a></cite><em><a>{recent}</a></em></td></tr></tbody>
<tbody id="normalthread_23"><tr><th><a href="x" class="s xst">招聘厨师</a></th>
<td class="by"><cite><a>poster</a></cite><em><span>{recent}</span></em></td></tr></tbody>
"""
THREAD = """<em id="authorposton5">发表于 2026-12-10 09:30</em>
<td class="t_f" id="postmessage_5"><i class="pstatus">本帖最后由 poster 编辑</i>
招聘 Java 开发，三年经验。<br>联系微信：dev_team88<div class="quote">引用</div></td>
<td class="t_f" id="postmessage_6">回复</td>"""


class DiscuzTests(unittest.TestCase):
    def test_listing_and_thread_become_a_capture_record(self):
        recent = (datetime.now(SYDNEY) - timedelta(days=2)).strftime("%Y-%-m-%-d %H:%M")
        forum = discuz.FREEOZ
        thread_url = forum.thread_url.format(thread_id="22")
        pages = Pages({forum.list_url.format(page=1): THREAD_LIST.format(recent=recent), thread_url: THREAD})
        found = list(forum.listing(pages, {"max_age_days": 30}))
        self.assertEqual([(item["url"], item["title"], item["state"]) for item in found],
                         [(thread_url, "Sydney 招聘 Java & Spring 开发", "NSW")])
        record = forum.read(pages, found[0])
        self.assertEqual(record["location"], "NSW")
        self.assertEqual(record["description"], "招聘 Java 开发，三年经验。\n联系微信：dev_team88\n\nListing details\nWeChat: dev_team88")
        self.assertEqual(datetime.fromisoformat(record["posted_at"]), datetime(2026, 12, 10, 9, 30, tzinfo=SYDNEY))

    def test_a_thread_behind_sign_in_is_rejected(self):
        forum = discuz.OURSTEPS
        candidate = {"url": forum.thread_url.format(thread_id="7"), "title": "招聘 Java", "state": "", "posted_at": None}
        with self.assertRaisesRegex(Rejected, "sign-in"):
            forum.read(Pages({candidate["url"]: "<div>抱歉，您尚未登录，没有权限访问该版块</div>"}), candidate)


class SydneyTodayTests(unittest.TestCase):
    def test_only_canonical_posting_addresses_are_followed(self):
        self.assertEqual(sydneytoday.posting_url("//www.sydneytoday.com/job_information/1726600335509008"),
                         "https://www.sydneytoday.com/job_information/1726600335509008")
        self.assertIsNone(sydneytoday.posting_url("//www.sydneytoday.com/job_information?page=2"))
        self.assertIsNone(sydneytoday.posting_url("/job_information-ha0-na0-ex0-hy5224"))

    def test_candidates_skip_pinned_old_and_unrelated_posts(self):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=SYDNEY)
        items = [
            {"href": "/job_information/1", "title": "火锅店招聘 IT", "pinned": True, "updated": "1天前更新"},
            {"href": "/job_information/2", "title": "Macquarie Park SaaS 开发程序员", "suburb": "Macquarie Park", "updated": "1天前更新"},
            {"href": "/job_information/3", "title": "Sydney IT support招聘1人", "suburb": "Sydney", "updated": "2个月前更新"},
            {"href": "/job_information/4", "title": "Kingsford WY Gaming 网管招聘", "updated": "3天前更新"},
        ]
        self.assertEqual(list(sydneytoday.candidates_from(items, now, 30)), [{
            "url": "https://www.sydneytoday.com/job_information/2",
            "title": "Macquarie Park SaaS 开发程序员", "suburb": "Macquarie Park"}])

    def test_posting_fields_become_a_capture_record(self):
        candidate = {"url": "https://www.sydneytoday.com/job_information/2", "title": "列表标题", "suburb": "Macquarie Park"}
        record = sydneytoday.record_from(candidate, {
            "title": "SaaS 开发程序员", "body": "\n   负责 .NET 开发  \n\n\n 实习转正 ", "updated": "更新时间 2026-12-12",
            "details": [["公司名称", "Example Pty Ltd"], ["工作性质", "全职,实习"], ["签证要求", "不限"], ["工资水平", "面议"]],
            "contact": "Jason",
        })
        self.assertEqual((record["title"], record["company"], record["location"]),
                         ("SaaS 开发程序员", "Example Pty Ltd", "Sydney, NSW (Macquarie Park)"))
        self.assertEqual(record["posted_label"], "Updated 2026-12-12")
        self.assertTrue(record["description"].startswith("负责 .NET 开发\n\n实习转正\n\nListing details\nJob type: 全职,实习\nPay: 面议\nContact: Jason"))
        with self.assertRaisesRegex(Rejected, "no description"):
            sydneytoday.record_from(candidate, {"title": "开发", "body": "  "})

    def test_a_verification_page_stops_the_board(self):
        page = MagicMock()
        page.url = "https://www.sydneytoday.com/robots.txt"
        page.title.return_value = "Just a moment..."
        page.goto.return_value.status = 403
        with patch.object(sydneytoday, "sleep"), self.assertRaises(Blocked):
            sydneytoday.Reader(page).open(sydneytoday.SEARCH_URL)

    def test_the_reader_follows_robots_txt(self):
        page = MagicMock()
        page.url = "https://www.sydneytoday.com/"
        page.title.return_value = ""
        page.goto.return_value.status = 200
        page.inner_text.return_value = "User-agent: *\nDisallow: /job_information?*\nDisallow: /user/\n"
        reader = sydneytoday.Reader(page)
        with patch.object(sydneytoday, "sleep") as pause:
            reader.open(sydneytoday.SEARCH_URL)
            with self.assertRaises(NotAllowed):
                reader.open("https://www.sydneytoday.com/user/1")
        self.assertEqual(reader.request_count, 2)
        pause.assert_called_once_with(4.0)


class Board:
    KEY, LABEL, HOSTS, USES_BROWSER = "demo", "Demo", ("demo.example",), False
    SEARCH_URL, SEARCH_NAME = "https://demo.example/jobs", "Demo Jobs"

    def __init__(self, outcomes):
        self.outcomes = outcomes
        self.read_urls = []

    def listing(self, reader, options):
        yield from ({"url": url, "title": title} for url, (title, _) in self.outcomes.items())

    def read(self, reader, candidate):
        self.read_urls.append(candidate["url"])
        outcome = self.outcomes[candidate["url"]][1]
        if isinstance(outcome, Exception):
            raise outcome
        return {"canonical_url": candidate["url"], "title": candidate["title"], "description": outcome}


class CollectionLoopTests(unittest.TestCase):
    def test_only_new_readable_job_ads_are_yielded(self):
        board = Board({
            "u1": ("Java 开发", "body"), "u2": ("Stored before", "body"), "u3": ("Sales engineer", "body"),
            "u4": ("求职 Java", Rejected("job seeker's post")), "u5": ("Python 开发", FetchError("HTTP 500")),
            "u6": ("Go 开发", "body"),
        })
        errors = []
        records = list(collect.new_postings(
            board, None, {}, known=lambda urls: {"u2"} & set(urls),
            excluded_title=lambda title: "sales" in title.casefold(), errors=errors))
        self.assertEqual([record["canonical_url"] for record in records], ["u1", "u6"])
        self.assertEqual(board.read_urls, ["u1", "u4", "u5", "u6"])
        self.assertEqual(errors, ["Failed to read u5 | HTTP 500"])

    def test_the_title_filter_reads_titles_that_mix_scripts(self):
        import re
        stored = re.compile(r"(?<!\w)intern(?!\w)|销售", re.I)  # The form the stored title filter uses.
        excluded = collect.mixed_script_filter(lambda title: stored.search(title or "") is not None)
        for title in ("招聘Intern一名", "IT Intern", "软件销售", "Java开发intern"):
            self.assertTrue(excluded(title), title)
        for title in ("招聘Java开发工程师", "International 软件公司招后端", "Internal tools 开发"):
            self.assertFalse(excluded(title), title)

    def test_left_out_posts_are_not_opened_again(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state/left_out.json"
            outcomes = {"u1": ("Java 开发", "body"), "u2": ("求职 Java", Rejected("job seeker's post")),
                        "u3": ("Python 开发", FetchError("timeout"))}
            arguments = dict(known=lambda urls: set(), excluded_title=lambda title: False, errors=[])
            first, memory = Board(outcomes), LeftOut(path, version="rules-1")
            self.assertEqual(len(list(collect.new_postings(first, None, {}, left_out=memory, **arguments))), 1)
            memory.save()
            self.assertEqual(first.read_urls, ["u1", "u2", "u3"])
            second = Board(outcomes)
            list(collect.new_postings(second, None, {}, left_out=LeftOut(path, version="rules-1"), **arguments))
            self.assertEqual(second.read_urls, ["u1", "u3"])  # A failed read is retried; a rejection is remembered.
            # New rules or a month's age bring the post back for another look.
            self.assertNotIn("u2", LeftOut(path, version="rules-2"))
            self.assertIn("u2", LeftOut(path, version="rules-1", today=date.today() + timedelta(days=29)))
            self.assertNotIn("u2", LeftOut(path, version="rules-1", today=date.today() + timedelta(days=31)))
            path.write_text("not json")
            self.assertEqual(LeftOut(path, version="rules-1").posts, {})

    def test_limit_and_access_errors(self):
        board = Board({"u1": ("Java", "body"), "u2": ("Python", "body")})
        self.assertEqual(len(list(collect.new_postings(board, None, {}, known=lambda urls: set(),
                                                        excluded_title=lambda title: False, errors=[], limit=1))), 1)
        blocked = Board({"u1": ("Java", Blocked("HTTP 403")), "u2": ("Python", "body")})
        with self.assertRaises(Blocked):
            list(collect.new_postings(blocked, None, {}, known=lambda urls: set(),
                                      excluded_title=lambda title: False, errors=[]))
        self.assertEqual(blocked.read_urls, ["u1"])

    def test_a_board_outside_its_visit_time_is_skipped_and_the_next_board_runs(self):
        closed, failing = Board({}), Board({})
        closed.KEY, failing.KEY = "closed", "failing"
        outcomes = {}

        def collect_board(key, conn, **_):
            raise NotAllowed("Outside the visit time") if key == "closed" else FetchError("3 requests failed in a row")

        with patch.dict(collect.BOARDS, {"closed": closed, "failing": failing}), \
                patch.object(collect, "connect"), patch.object(collect, "collect_board", collect_board):
            failed = collect.collect_boards(["closed", "failing"], outcomes=outcomes, settings={})
        self.assertTrue(failed)
        self.assertEqual(outcomes["closed"], {"status": "skipped", "error": "Outside the visit time"})
        self.assertEqual(outcomes["failing"], {"status": "failed", "error": "3 requests failed in a row"})
        with patch.dict(collect.BOARDS, {"closed": closed}), patch.object(collect, "connect"), \
                patch.object(collect, "collect_board", collect_board):
            self.assertFalse(collect.collect_boards(["closed"], settings={}))

    def test_board_options_come_from_the_workflow_settings(self):
        settings = {"community": {"delay_seconds": 3, "yeeyi": {"max_age_days": 2}}}
        self.assertEqual(collect.board_options("yeeyi", settings), {"delay_seconds": 3, "max_age_days": 2})
        self.assertEqual(collect.board_options("freeoz", {}), {"delay_seconds": 2.5})
        self.assertEqual(set(collect.board_options("yeeyi")["cities"]) - set(yeeyi.CITIES), set())


class WiringTests(unittest.TestCase):
    def test_postings_name_their_board(self):
        self.assertEqual(source_for_url("https://www.yeeyi.com/classified-advertisement/au/sydney/jobs/1/"), "Yeeyi")
        self.assertEqual(source_for_url("https://www.freeoz.org/ibbs/thread-1-1-1.html"), "FreeOZ")
        self.assertEqual(source_for_url("https://www.oursteps.com.au/bbs/forum.php?mod=viewthread&tid=1"), "Oursteps")
        self.assertEqual(source_for_url("https://www.sydneytoday.com/job_information/1"), "Sydney Today")
        self.assertEqual(source_for_url("https://www.seek.com.au/job/1"), "SEEK")

    def test_the_pipeline_and_scheduler_know_every_board(self):
        self.assertEqual(set(collect.BOARDS), {"yeeyi", "freeoz", "oursteps", "sydneytoday", "careers", "linkedinposts"})
        self.assertLessEqual(set(collect.BOARDS), set(daily_pipeline.SOURCES))
        self.assertLessEqual(set(daily_pipeline.FULL_SOURCES), set(daily_pipeline.SOURCES))
        self.assertLess(set(daily_pipeline.DEFAULT_SOURCES), set(daily_pipeline.FULL_SOURCES))
        self.assertFalse(hasattr(scheduler, "SCHEDULED_SOURCES"))  # The pipeline chooses a scheduled run's sources.

    def test_a_regular_collection_reads_the_job_boards_and_a_full_one_adds_the_community_sources(self):
        self.assertEqual(daily_pipeline.DEFAULT_SOURCES, ("linkedin", "seek", "indeed", "careers"))
        self.assertEqual(daily_pipeline.FULL_SOURCES[:4], daily_pipeline.DEFAULT_SOURCES)
        self.assertEqual(set(daily_pipeline.FULL_SOURCES) - set(daily_pipeline.DEFAULT_SOURCES),
                         {"yeeyi", "freeoz", "oursteps", "sydneytoday", "linkedinposts"})

    def test_scheduled_runs_are_full_on_the_configured_weekday_slots_only(self):
        from datetime import date
        monday, wednesday, friday = date(2026, 12, 14), date(2026, 12, 16), date(2026, 12, 18)
        self.assertEqual(daily_pipeline.full_slots(["wed 13:30", "Friday 07:00"]), {(2, "13:30"), (4, "07:00")})
        self.assertEqual(daily_pipeline.full_slots(daily_pipeline.SETTINGS["workflow"]["full_runs"]), {(2, "13:30"), (4, "13:30")})
        for day, slot, trigger, full in (
            (wednesday, "13:30", "scheduled", True), (friday, "13:30", "scheduled", True),
            (wednesday, "07:00", "scheduled", False), (monday, "13:30", "scheduled", False),
            (wednesday, None, "manual", False), (wednesday, "13:30", "manual", False),
        ):
            self.assertEqual(daily_pipeline.is_full_run(day, slot, trigger), full, (day, slot, trigger))
        self.assertFalse(daily_pipeline.is_full_run(wednesday, "13:30", "scheduled", {"workflow": {}}))
        with self.assertRaisesRegex(ValueError, "weekday"):
            daily_pipeline.full_slots(["13:30"])

    def test_only_browser_sources_need_the_chrome_window(self):
        outcomes = {}
        with patch.object(daily_pipeline, "collect_from_browser") as browser, \
                patch.object(daily_pipeline, "collect_boards", return_value=False) as boards:
            self.assertFalse(daily_pipeline.collect_sources("cdp", ["yeeyi", "freeoz"], [], outcomes=outcomes))
            browser.assert_not_called()
            boards.assert_called_once_with(["yeeyi", "freeoz"], limit=None, run_ids=[], outcomes=outcomes)
            browser.return_value = True
            self.assertTrue(daily_pipeline.collect_sources("cdp", ["seek", "sydneytoday", "yeeyi"], [], outcomes=outcomes))
            browser.assert_called_once_with("cdp", ["seek"], [], None, outcomes, ["sydneytoday"])


if __name__ == "__main__":
    unittest.main()
