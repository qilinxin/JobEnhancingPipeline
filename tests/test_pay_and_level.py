"""Check the pay and level labels shown on a job card."""
import unittest

from storage.metadata import level_label, pay_in, pay_label


class PayTests(unittest.TestCase):
    def test_yearly_daily_and_hourly_pay_is_shortened(self):
        for text, label in {
            "Salary: $140,000 - $160,000 base, plus superannuation": "$140k–$160k",
            "$120-140k + super": "$120k–$140k",
            "A$150K/yr - A$180K/yr": "$150k–$180k",
            "From $150,000 a year": "$150k",
            "Rate: Up to $785 per day including superannuation": "$785/day",
            "$900 – $1,050/day": "$900–$1,050/day",
            "$95 - $110 p/h": "$95–$110/hr",
        }.items():
            with self.subTest(text=text):
                self.assertEqual(pay_in(text), label)

    def test_other_money_is_not_pay(self):
        for text in ("our path to $10B in revenue", "raised $50,000,000", "a $1,000 learning budget",
                     "$50,000 sign-on bonus", "$2.5 billion in assets", "$600 - $750", ""):
            with self.subTest(text=text):
                self.assertIsNone(pay_in(text))

    def test_the_nearest_period_word_belongs_to_the_figure(self):
        self.assertEqual(pay_in("$175k – $205k + Super + Bonus | $900 – $1,050/day"), "$175k–$205k")

    def test_the_pay_field_comes_first_and_needs_no_period_word(self):
        capture = {"salary_text": "$600 - $750", "title": "Java Developer", "description": "Salary $120,000 per annum."}
        self.assertEqual(pay_label(capture), "$600–$750/day")
        self.assertEqual(pay_label(dict(capture, salary_text=None)), "$120k")
        self.assertIsNone(pay_label({"title": "Java Developer", "description": "Competitive salary."}))


class LevelTests(unittest.TestCase):
    def test_level_comes_from_the_title(self):
        for title, label in {
            "Senior Java Engineer": "Senior", "Sr. Software Engineer": "Senior", "Software Engineer III": "Senior",
            "Mid-Level Developer": "Mid", "Software Engineer II": "Mid", "Mid/Senior Backend Engineer": "Mid–Senior",
            "Junior Developer": "Junior", "Graduate Software Engineer": "Junior", "Associate Full Stack AI Engineer": "Junior",
            "Software Engineer I": "Junior", "Senior Technical Lead": "Lead", "Staff Software Engineer": "Lead",
            "Principal Engineer": "Lead", "Software Engineer": None, "Java Developer": None,
        }.items():
            with self.subTest(title=title):
                self.assertEqual(level_label({"title": title}), label)


if __name__ == "__main__":
    unittest.main()
