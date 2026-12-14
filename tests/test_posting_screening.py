"""Clearance wording and the limited-detail rule."""
import unittest

from storage.metadata import derive_metadata
from storage.visibility import DISPLAY_SCORE, THIN_POSTING_LENGTH, THIN_POSTING_PENALTY, is_thin, score_adjustments


def clearance(text):
    return derive_metadata({"title": "Engineer", "company": "A", "location": "Canberra", "posted_label": None,
                            "description": text})[1]


class ClearanceWordingTests(unittest.TestCase):
    def test_a_clearance_the_applicant_must_already_hold_is_a_requirement(self):
        for text in (
            "Based in Canberra, with a current Security Clearance (NV1 or NV2)",
            "Australian citizenship with current Baseline security clearance",
            "Mandatory eligibility: Australian Citizen holding an active Baseline security clearance",
            "Have or be able to obtain an active Australian Defence security clearance",
            "Currently hold an Australian Government security clearance at NV1, NV2 or TSPV level",
            "We can only consider Australian Citizens who hold a minimum of NV1 security clearance",
            "Must hold AGSVA clearance",
        ):
            self.assertTrue(clearance(text), text)

    def test_a_clearance_that_only_helps_is_not_a_requirement(self):
        for text in (
            "Holding an existing NV1 or Baseline clearance level would be highly beneficial",
            "A current NV1 clearance is desirable",
            "An active security clearance is highly regarded but not required",
            "Ideally you hold a current baseline clearance",
            "You will clear the current backlog and maintain security controls",
            "Experience with the current security tooling",
        ):
            self.assertFalse(clearance(text), text)


class LimitedDetailTests(unittest.TestCase):
    def test_a_short_posting_is_thin_and_chinese_text_counts_three_to_a_character(self):
        self.assertTrue(is_thin("Java developer wanted. " * 10))
        self.assertFalse(is_thin("x" * THIN_POSTING_LENGTH))
        self.assertTrue(is_thin("招" * (THIN_POSTING_LENGTH // 3 - 1)))
        self.assertFalse(is_thin("招" * (THIN_POSTING_LENGTH // 3 + 1)))
        self.assertFalse(is_thin(None))

    def test_adjustments_name_each_reason(self):
        long_text = "x" * THIN_POSTING_LENGTH
        self.assertEqual(score_adjustments({"description": long_text}), [])
        self.assertEqual(score_adjustments({"description": "short"}), [("limited detail adjustment", THIN_POSTING_PENALTY)])
        both = score_adjustments({"description": "short", "delivery_reviewed_at": 1, "reviewed_delivery_model": "Client delivery"})
        self.assertEqual([reason for reason, _ in both], ["outsourcing adjustment", "limited detail adjustment"])

    def test_the_displayed_score_applies_both_adjustments_and_never_goes_below_zero(self):
        self.assertIn("octet_length(c.description)", DISPLAY_SCORE)
        self.assertIn("Client delivery", DISPLAY_SCORE)
        self.assertIn("GREATEST(", DISPLAY_SCORE)
        self.assertTrue(DISPLAY_SCORE.startswith("CASE WHEN c.match_score IS NULL THEN NULL"))

    def test_the_list_marks_a_thin_posting(self):
        from datetime import date, datetime, timezone
        from web.library_view import render_library
        row = dict(id=1, title="Engineer", company="A", location="Sydney", city="Sydney", posted_label=None,
                   captured_at=datetime(2026, 12, 14, tzinfo=timezone.utc), display_score=70, delivery_reviewed_at=None,
                   reviewed_delivery_model=None, key_technologies=[], salary_text=None, description="Short text.",
                   citizenship_pr_required=False, canonical_url="https://www.seek.com.au/job/1", applied_at=None,
                   excluded_at=None, source="SEEK", source_language="en")
        self.assertIn(">Limited detail</span>", render_library([row], [], date(2026, 12, 14)))
        row["description"] = "x" * THIN_POSTING_LENGTH
        self.assertNotIn(">Limited detail</span>", render_library([row], [], date(2026, 12, 14)))


if __name__ == "__main__":
    unittest.main()
