"""Repeated postings: which later listing is merged into which earlier one."""
import unittest
from datetime import datetime, timedelta, timezone

from workflow.duplicates import pair_up, same_role

DAY = datetime(2026, 12, 1, tzinfo=timezone.utc)
TEXT = "\n".join(f"Requirement number {n} about building and running services." for n in range(20))


def listing(capture_id, job_id, *, title="Senior Java Engineer", city="Sydney", text=TEXT, day=0, marked=False, company="Acme",
            shown=True):
    return {"id": capture_id, "job_id": job_id, "title": title, "company": company, "city": city, "description": text,
            "captured_at": DAY + timedelta(days=day), "source": "SEEK", "marked": marked, "shown": shown}


def ids(pairs):
    return [(row["id"], original["id"]) for row, original in pairs]


class RepeatedPostingTests(unittest.TestCase):
    def test_a_reworded_listing_from_another_day_is_merged_into_the_earliest(self):
        reworded = TEXT.replace("Requirement number 3 ", "Requirement three ") + "\nApply through our careers page."
        pairs = pair_up([listing(9, 3, text=reworded, day=6, company="Acme Pty Ltd")], [listing(4, 2, day=2), listing(1, 1)])
        self.assertEqual(ids(pairs), [(9, 1)])

    def test_title_city_text_and_time_each_keep_listings_apart(self):
        earlier = [listing(1, 1)]
        self.assertEqual(pair_up([listing(9, 3, title="Lead Java Engineer")], earlier), [])
        self.assertEqual(pair_up([listing(9, 3, city="Melbourne")], earlier), [])
        self.assertEqual(pair_up([listing(9, 3, text="\n".join(f"Another duty {n}." for n in range(20)))], earlier), [])
        self.assertEqual(pair_up([listing(9, 3, day=8)], earlier, window_days=7), [])
        self.assertEqual(ids(pair_up([listing(9, 3, day=7)], earlier, window_days=7)), [(9, 1)])
        # A listing without a city can still repeat one that names it.
        self.assertTrue(same_role(listing(9, 3, city=None), earlier[0]))

    def test_a_role_listed_again_after_the_window_is_a_new_posting(self):
        # Nine days on the role was advertised again: that listing stays, and a later one repeats it.
        pairs = pair_up([listing(8, 3, day=9), listing(9, 4, day=12)], [listing(1, 1)], window_days=7)
        self.assertEqual(ids(pairs), [(9, 8)])

    def test_the_same_job_seen_again_and_a_marked_job_are_left_alone(self):
        earlier = [listing(1, 1)]
        self.assertEqual(pair_up([listing(9, 1, day=3)], earlier), [])
        self.assertEqual(pair_up([listing(9, 3, day=3, marked=True)], earlier), [])

    def test_a_listing_is_not_merged_into_one_that_is_hidden(self):
        # The earlier listing scored below the library's threshold: the repeat is scored on its own.
        self.assertEqual(pair_up([listing(9, 3, day=3)], [listing(1, 1, shown=False)]), [])
        # A hidden listing the applicant excluded or applied to still absorbs its repeats.
        self.assertEqual(ids(pair_up([listing(9, 3, day=3)], [listing(1, 1, shown=False, marked=True)])), [(9, 1)])
        # The next shown listing is the original instead.
        self.assertEqual(ids(pair_up([listing(9, 3, day=3)], [listing(1, 1, shown=False), listing(2, 2, day=1)])), [(9, 2)])

    def test_repeats_within_one_collection_point_at_a_listing_that_stays(self):
        pairs = pair_up([listing(5, 5), listing(6, 6), listing(7, 7)], [])
        self.assertEqual(ids(pairs), [(6, 5), (7, 5)])

    def test_the_pipeline_merges_before_reviewing(self):
        from pathlib import Path
        source = (Path(__file__).resolve().parents[1] / "workflow/daily_pipeline.py").read_text(encoding="utf-8")
        self.assertLess(source.index("duplicates.merge_runs"), source.index('"company_review", lambda'))


if __name__ == "__main__":
    unittest.main()
