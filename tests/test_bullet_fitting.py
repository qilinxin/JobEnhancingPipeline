import unittest

from documents import bullet_scores, fitting

MASTER = """## Work Experience
### Engineer — First Company
**Dates:** 2020 – 2023

**Note for the writer:** This paragraph is not a bullet.

1. A numbered note is not a bullet either.

- Built **Java and Spring Boot** services for payments, handling duplicate requests across systems.
- Used **Jira** to track engineering work.
- Tuned **SQL** queries to reduce load on the production database.
### Engineer — Second Company
- Built **React** components for the application.
- Wrote runbooks and documentation.
## Skills
- Java
"""


class BulletScoreTests(unittest.TestCase):
    def test_every_bullet_of_every_role_is_listed_and_notes_are_not(self):
        roles = bullet_scores.master_roles(MASTER)
        self.assertEqual([heading for heading, _ in roles], ["Engineer — First Company", "Engineer — Second Company"])
        self.assertEqual([len(bullets) for _, bullets in roles], [3, 2])

    def test_skills_do_not_count_the_same(self):
        java = bullet_scores.score("Used **Java** at work.")
        jira = bullet_scores.score("Used **Jira** at work.")
        self.assertGreater(java["skills"], jira["skills"])
        self.assertEqual(java["shown"], ["java"])

    def test_what_was_done_counts_beside_the_skill(self):
        built = bullet_scores.score("Built Java services for payments, handling duplicate requests across systems.")
        used = bullet_scores.score("Used Java for payments.")
        self.assertGreater(built["substance"], used["substance"])
        self.assertGreater(built["score"], used["score"])

    def test_a_skill_the_posting_names_raises_the_score(self):
        bullet = "Built React components for the application."
        general = bullet_scores.score(bullet)
        wanted = bullet_scores.score(bullet, "We need a React engineer.")
        other = bullet_scores.score(bullet, "We need a Kubernetes engineer.")
        self.assertEqual(general["posting"], 0)
        self.assertEqual(other["score"], general["score"])
        self.assertGreater(wanted["score"], general["score"])
        self.assertEqual(wanted["wanted"], ["react"])

    def test_listing_more_tools_does_not_keep_adding(self):
        three = bullet_scores.score("Built Java, Spring Boot and microservices.")
        five = bullet_scores.score("Built Java, Spring Boot, microservices, Jira and Maven.")
        self.assertEqual(three["skills"], five["skills"])

    def test_javascript_and_sql_injection_are_not_java_and_sql(self):
        self.assertNotIn("java", bullet_scores.skills_in("Built JavaScript pages."))
        self.assertNotIn("sql", bullet_scores.skills_in("Fixed SQL injection findings."))
        self.assertIn("security", bullet_scores.skills_in("Fixed SQL injection findings."))

    def test_every_weighted_skill_can_be_recognised(self):
        self.assertTrue(bullet_scores.WEIGHTS)
        self.assertTrue(all(1 <= weight <= 10 for weight in bullet_scores.WEIGHTS.values()))
        self.assertEqual(set(bullet_scores.SKILL_PATTERNS), set(bullet_scores.WEIGHTS))

    def test_table_lists_each_bullet_with_its_score(self):
        table = bullet_scores.table(MASTER, "Java and SQL role")
        rows = [line for line in table.splitlines() if line.startswith("| ") and not line.startswith("| Score")]
        self.assertEqual(len(rows), 5)
        self.assertIn("**java**", table)


def bullet(text, quote=None):
    return {"text": text, "master_quote": quote or text}


class Pages:
    """A stand-in for rendering: each bullet takes a fixed share of its page."""

    def __init__(self, plan, groups, base, per_bullet=0.1):
        self.plan, self.groups, self.base, self.per_bullet, self.renders = plan, groups, base, per_bullet, 0

    def __call__(self):
        self.renders += 1
        counts = {role["role_index"]: len(role["bullets"]) for role in self.plan["resume_roles"]}
        pages = []
        for group, base in zip(self.groups, self.base):
            used = base + self.per_bullet * sum(counts[role] for role in group)
            while used > 1.0001:  # what does not fit runs on to a page of its own
                pages.append(0.0)
                used -= 1
            pages.append(round(1 - used, 4))
        return pages


def five_roles(counts):
    roles = [{"role_index": index} for index in (10, 20, 30, 40, 50)]
    plan = {"resume_roles": [{"role_index": role["role_index"], "bullets": [bullet(f"Planned {role['role_index']}-{n}") for n in range(count)]}
                             for role, count in zip(roles, counts)]}
    return roles, plan


def scores_for(plan, pools, planned=50):
    scores = {id(item): planned for role in plan["resume_roles"] for item in role["bullets"]}
    for pool in pools.values():
        for position, item in enumerate(pool):
            scores[id(item)] = 90 - position
    return scores


class FittingTests(unittest.TestCase):
    def test_the_five_role_layout_has_two_roles_on_the_first_page(self):
        roles, _ = five_roles([1] * 5)
        self.assertEqual(fitting.page_groups(roles), [[10, 20], [30, 40, 50]])
        self.assertEqual(fitting.page_groups(roles[:4]), [[10, 20, 30, 40]])

    def test_pages_with_room_are_filled_with_the_strongest_unused_bullets(self):
        roles, plan = five_roles([2, 3, 2, 1, 1])  # pages 50% and 40% full
        pools = {index: [bullet(f"Spare {index}-{n}") for n in range(6)] for index in (10, 20, 30, 40, 50)}
        scores = scores_for(plan, pools)
        scores[id(pools[20][0])] = 99
        measure = Pages(plan, fitting.page_groups(roles), base=[0.0, 0.0])
        changes, pages = fitting.fit(plan, roles, scores, pools, measure)
        self.assertTrue(all(blank <= fitting.BLANK_SHARE for blank in pages), pages)
        self.assertEqual(len(pages), 2)
        self.assertEqual({change["change"] for change in changes}, {"added"})
        self.assertEqual(sum(len(role["bullets"]) for role in plan["resume_roles"]), 18)
        # The strongest spare bullet goes in, and above the planned bullets it outscores.
        self.assertEqual(plan["resume_roles"][1]["bullets"][0]["text"], "Spare 20-0")

    def test_an_overflow_loses_its_weakest_bullets_first(self):
        roles, plan = five_roles([4, 5, 5, 4, 4])  # second page holds 13 of 10
        scores = scores_for(plan, {})
        weakest = plan["resume_roles"][3]["bullets"][1]
        scores[id(weakest)] = 5
        measure = Pages(plan, fitting.page_groups(roles), base=[0.0, 0.0])
        changes, pages = fitting.fit(plan, roles, scores, {index: [] for index in (10, 20, 30, 40, 50)}, measure)
        self.assertEqual(len(pages), 2)
        removed = [change for change in changes if change["change"] == "removed"]
        self.assertEqual(len(removed), 3)
        self.assertEqual(removed[0]["text"], weakest["text"])
        self.assertTrue(all(len(role["bullets"]) >= fitting.ROLE_MIN_BULLETS for role in plan["resume_roles"]))
        self.assertEqual(len(plan["resume_roles"][0]["bullets"]), 4)  # the first page was not the one that overflowed

    def test_a_bullet_that_no_longer_fits_is_taken_back(self):
        roles, plan = five_roles([4, 4, 3, 3, 3])  # pages 80% and 90% full
        pools = {index: [bullet(f"Spare {index}-{n}") for n in range(4)] for index in (10, 20, 30, 40, 50)}
        measure = Pages(plan, fitting.page_groups(roles), base=[0.0, 0.0], per_bullet=0.1)
        fitting_blank = fitting.BLANK_SHARE
        fitting.BLANK_SHARE = 0.05  # ask for fuller pages than a whole bullet allows
        try:
            changes, pages = fitting.fit(plan, roles, scores_for(plan, pools), pools, measure)
        finally:
            fitting.BLANK_SHARE = fitting_blank
        self.assertEqual(len(pages), 2)
        self.assertLessEqual(measure.renders, fitting.MAX_RENDERS + 2)
        self.assertEqual([change["change"] for change in changes], ["added", "added", "added"])
        self.assertEqual(sum(len(role["bullets"]) for role in plan["resume_roles"]), 20)

    def test_a_resume_that_cannot_reach_two_pages_is_refused(self):
        roles, plan = five_roles([1, 1, 1, 1, 1])
        measure = Pages(plan, fitting.page_groups(roles), base=[0.5, 1.2])
        with self.assertRaises(ValueError):
            fitting.fit(plan, roles, scores_for(plan, {}), {}, measure)

    def test_unused_master_bullets_are_offered_in_score_order_without_repeats_or_weak_ones(self):
        sources = {10: MASTER.split("### ")[1], 20: MASTER.split("### ")[2].split("## Skills")[0]}
        plan = {"resume_roles": [
            {"role_index": 10, "bullets": [bullet("Built Java and Spring Boot payment services.",
                                                  "Built **Java and Spring Boot** services for payments")]},
            {"role_index": 20, "bullets": [bullet("Built React components.", "Built **React** components for the application.")]}]}
        scores, pools = fitting.scored_plan(plan, sources, "Java and SQL role")
        self.assertEqual([item["master_quote"] for item in pools[10]], ["Tuned **SQL** queries to reduce load on the production database."])
        self.assertEqual(pools[10][0]["text"], "Tuned SQL queries to reduce load on the production database.")  # the plan uses no bold
        self.assertEqual(pools[20], [] if bullet_scores.score("Wrote runbooks and documentation.")["score"] < fitting.FILL_MIN_SCORE else pools[20])
        planned = plan["resume_roles"][0]["bullets"][0]
        self.assertEqual(scores[id(planned)], bullet_scores.score(
            "Built **Java and Spring Boot** services for payments, handling duplicate requests across systems.", "Java and SQL role")["score"])

    def test_added_bullets_keep_bold_when_the_plan_uses_it(self):
        sources = {10: MASTER.split("### ")[1]}
        plan = {"resume_roles": [{"role_index": 10, "bullets": [bullet("Built **Java** services.", "Built **Java and Spring Boot** services for payments")]}]}
        _, pools = fitting.scored_plan(plan, sources, "")
        self.assertIn("**SQL**", pools[10][0]["text"])

    def test_same_bullet_sees_a_reworded_copy(self):
        self.assertTrue(fitting.same_bullet("Built **Java and Spring Boot** services for payments", "Built Java and Spring Boot payment services."))
        self.assertFalse(fitting.same_bullet("Built React components for the application.", "Tuned SQL queries to reduce load."))
        self.assertFalse(fitting.same_bullet(
            "Worked with Oracle stored procedures on a telecommunications identity and access management platform.",
            "Built account administration, authentication and authorisation features using Java and Oracle for a telecommunications identity and access management platform."))


if __name__ == "__main__":
    unittest.main()
