"""Check that one posting text keeps one assessment across listings and rescoring."""
import unittest

from scoring.match_review import REQUIREMENT_FIELDS, SIMILAR_POSTING, earlier_assessment, overlap, recorded, same_posting, starting_point

BODY = "\n".join(f"Requirement {number}: build and support service number {number} for lending customers." for number in range(40))
REWORDED = BODY.replace("Requirement 7: build and support", "Requirement 7: lead the design of").replace(
    "service number 30 for lending customers.", "service number 30 for lending customers, with expert Kafka.").replace(
    "Requirement 12: build and support", "Requirement 12: own")
ABOUT = "\n".join(f"About us, part {number}: we value our people and our customers." for number in range(15))


def capture(identifier, description=BODY, title="Software Engineer", **ledger):
    item = dict(name="Java", category="technical", jd_quote="build and support", required_level=3, evidence_level=3,
                resume_quote="Java", explanation="Direct.", available=100.0, earned=100.0, status="met")
    return {"id": identifier, "title": title, "description": description,
            "match_breakdown": dict(requirements=[item], java_role="core", **ledger)}


class SamePostingTests(unittest.TestCase):
    def test_spacing_bullets_and_boilerplate_do_not_make_a_new_posting(self):
        self.assertTrue(same_posting(capture(1), capture(2, BODY.replace("\n", "\n\n• ").upper())))
        self.assertTrue(same_posting(capture(1), capture(2, BODY + " Click apply now. We welcome everyone to apply.")))
        self.assertTrue(same_posting(capture(1, ABOUT + "\n" + BODY), capture(2)))

    def test_another_title_or_another_text_is_another_posting(self):
        self.assertFalse(same_posting(capture(1), capture(2, title="Senior Software Engineer")))
        other = " ".join(f"Duty {number}: operate warehouse system {number} across retail stores." for number in range(40))
        self.assertFalse(same_posting(capture(1), capture(2, other)))
        self.assertFalse(same_posting(capture(1), capture(2, "")))

    def test_a_reworded_requirement_makes_a_similar_posting_not_the_same_one(self):
        self.assertFalse(same_posting(capture(1), capture(2, REWORDED)))
        self.assertGreaterEqual(overlap(capture(1), capture(2, REWORDED)), SIMILAR_POSTING)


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

    def test_the_same_posting_comes_before_a_similar_one(self):
        scored = [capture(9, REWORDED, basis="now"), capture(3, basis="old")]
        self.assertEqual([earlier_assessment(capture(5), scored, "now")[key] for key in ("capture", "same")], [3, True])
        self.assertEqual([earlier_assessment(capture(5), scored[:1], "now")[key] for key in ("capture", "same")], [9, False])

    def test_a_similar_assessment_keeps_what_this_text_can_quote_and_names_the_new_lines(self):
        earlier = earlier_assessment(capture(5, REWORDED), [capture(9)], "now")
        earlier["requirements"].append(dict(earlier["requirements"][0], name="Design", jd_quote="Requirement 7: build and support"))
        point = starting_point(earlier, capture(5, REWORDED))
        self.assertEqual([item["name"] for item in point["requirements"]], ["Java"])
        self.assertEqual(point["new_lines"], [
            "Requirement 7: lead the design of service number 7 for lending customers.",
            "Requirement 12: own service number 12 for lending customers.",
            "Requirement 30: build and support service number 30 for lending customers, with expert Kafka."])
        self.assertNotIn("new_lines", starting_point(earlier_assessment(capture(5), [capture(9)], "now"), capture(5)))


if __name__ == "__main__":
    unittest.main()
