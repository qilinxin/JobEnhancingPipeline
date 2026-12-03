"""Check the Java alignment rules the application applies itself."""
import unittest

from scoring.match_review import JAVA_FACTORS, SCHEMA, java_alignment


class JavaAlignmentTests(unittest.TestCase):
    def test_title_naming_java_is_core(self):
        for title in ("Senior Java Engineer", "Software Engineer (Java/AWS)", "java developer", "Engineer - Java, Kotlin"):
            self.assertEqual(java_alignment(title, "peripheral"), "core", title)

    def test_other_titles_keep_the_assessed_role(self):
        for title in ("JavaScript Developer", "Senior Software Engineer", "", None):
            self.assertEqual(java_alignment(title, "peripheral"), "peripheral", title)
        self.assertEqual(java_alignment("Platform Engineer", "absent"), "absent")

    def test_every_role_the_model_may_return_has_a_factor(self):
        roles = SCHEMA["properties"]["matches"]["items"]["properties"]["java_role"]["enum"]
        self.assertEqual(set(roles), set(JAVA_FACTORS))
        self.assertEqual(set(roles), {"core", "peripheral", "absent"})


if __name__ == "__main__":
    unittest.main()
