"""Check that one posting text keeps one assessment across listings and rescoring."""
import unittest

from scoring.match_review import REQUIREMENT_FIELDS, earlier_assessment, recorded, same_posting

BODY = " ".join(f"Requirement {number}: build and support service number {number} for lending customers." for number in range(40))


def capture(identifier, description=BODY, title="Software Engineer", **ledger):
    item = dict(name="Java", category="technical", jd_quote="build and support", required_level=3, evidence_level=3,
                resume_quote="Java", explanation="Direct.", available=100.0, earned=100.0, status="met")
    return {"id": identifier, "title": title, "description": description,
            "match_breakdown": dict(requirements=[item], java_role="core", **ledger)}


class SamePostingTests(unittest.TestCase):
    def test_spacing_bullets_and_boilerplate_do_not_make_a_new_posting(self):
        self.assertTrue(same_posting(capture(1), capture(2, BODY.replace(" ", "\n\n• ", 5).upper())))
        self.assertTrue(same_posting(capture(1), capture(2, BODY + " Click apply now. We welcome everyone to apply.")))

    def test_another_title_or_another_text_is_another_posting(self):
        self.assertFalse(same_posting(capture(1), capture(2, title="Senior Software Engineer")))
        other = " ".join(f"Duty {number}: operate warehouse system {number} across retail stores." for number in range(40))
        self.assertFalse(same_posting(capture(1), capture(2, other)))
        self.assertFalse(same_posting(capture(1), capture(2, "")))


class EarlierAssessmentTests(unittest.TestCase):
    def test_recorded_assessment_holds_what_the_model_returned(self):
        result = recorded(capture(7, basis="b1", assessed_java_role="peripheral", details="Resume evidence: ..."))
        self.assertEqual(set(result["requirements"][0]), set(REQUIREMENT_FIELDS))
        self.assertEqual((result["capture"], result["basis"], result["java_role"]), (7, "b1", "peripheral"))
        self.assertEqual(recorded(capture(8))["java_role"], "core")

    def test_current_basis_comes_first_then_the_capture_itself_then_the_latest(self):
        row = capture(5)
        scored = [capture(9, basis="old"), capture(5, basis="old"), capture(3, basis="now")]
        self.assertEqual(earlier_assessment(row, scored, "now")["capture"], 3)
        self.assertEqual(earlier_assessment(row, scored[:2], "now")["capture"], 5)
        self.assertEqual(earlier_assessment(row, scored[:1], "now")["capture"], 9)
        self.assertIsNone(earlier_assessment(row, [capture(9, title="Data Engineer")], "now"))


if __name__ == "__main__":
    unittest.main()
