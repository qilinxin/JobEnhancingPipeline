"""Title filter suggestions: which phrases the scores so far support."""
import unittest

from storage.title_suggestions import matcher, phrases, suggest


def scored(title, score, applied=False):
    return (title, score, applied)


MANAGERS = [scored(f"Engineering Manager, Team {n}", 30 + n) for n in range(6)]
# Postings that did well, so the plain words around the phrase are not suggested themselves.
GOOD = [scored("Software Engineer", 80), scored("Engineering Lead", 70), scored("Team Lead", 66), scored("QA/Test Lead", 75)]


class TitleSuggestionTests(unittest.TestCase):
    def test_phrases_are_neighbouring_words_within_punctuation(self):
        found = phrases("Senior Engineering Manager (Payments) - Sydney")
        self.assertLessEqual({"engineering manager", "manager", "engineering", "payments", "senior"}, found)
        self.assertNotIn("manager payments", found)   # punctuation separates them
        self.assertNotIn("senior engineering", found)  # a level does not start a phrase
        self.assertNotIn("sydney", found)

    def test_a_phrase_that_never_scores_is_suggested_once_at_its_shortest(self):
        suggestions = suggest(MANAGERS + GOOD, threshold=55)
        self.assertEqual([item["keyword"] for item in suggestions], ["manager"])
        self.assertEqual((suggestions[0]["jobs"], suggestions[0]["best"]), (6, 35))
        self.assertEqual(suggestions[0]["examples"][0], "Engineering Manager, Team 5")

    def test_one_good_score_or_one_application_withdraws_the_suggestion(self):
        keywords = lambda rows: [item["keyword"] for item in suggest(rows + GOOD, threshold=55)]
        self.assertEqual(keywords(MANAGERS + [scored("Product Manager", 61)]), ["engineering manager"])
        self.assertEqual(keywords(MANAGERS + [scored("Engineering Manager", 20, applied=True)]), [])
        self.assertEqual(keywords(MANAGERS[:4]), [])  # too few postings to judge

    def test_the_count_is_what_a_filter_would_match(self):
        self.assertTrue(matcher("engineering manager").search("Senior Engineering  Manager"))
        self.assertFalse(matcher("net").search("Internet Engineer"))
        rows = [scored(f"QA Engineer {n}", 40) for n in range(5)]
        self.assertEqual([item["keyword"] for item in suggest(rows + GOOD[:1], threshold=55)], ["qa"])
        # "qa" would also hide the well-scored "QA/Test Lead", so the narrower phrase is suggested instead.
        self.assertEqual([item["keyword"] for item in suggest(rows + GOOD, threshold=55)], ["qa engineer"])

    def test_the_filters_page_offers_each_suggestion_with_an_add_button(self):
        from pathlib import Path
        source = (Path(__file__).resolve().parents[1] / "web/app.py").read_text(encoding="utf-8")
        self.assertIn("title_suggestions.current(conn)", source)
        self.assertIn('name="action" value="add">Add filter</button>', source)


if __name__ == "__main__":
    unittest.main()
