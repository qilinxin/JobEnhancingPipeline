"""Check requirement detection and database enforcement after the migration."""
import unittest
from storage.postgres import connect


class CitizenshipScreeningTests(unittest.TestCase):
    def test_requirement_clauses(self):
        cases = {
            'Only candidates based in Australia who hold Australian citizenship or permanent residency can apply.': True,
            'Applicants must be Australian citizens or permanent residents.': True,
            'Australian Citizenship Mandatory | Baseline Security Clearance Required': True,
            'Java Developer (Aus citizen / PR)': False,  # The full JD establishes mandatory eligibility.
            'Australian Citizenship.': True,
            'Applicants must be based in Sydney and hold full Australian working rights (Australian or NZ citizen, or permanent resident).': True,
            'Must be an Australian Citizen and hold NV1 clearance (NV2 preferred).': True,
            'Australian citizenship or PR is preferred.': False,
            'Australian citizenship is not required.': False,
            'We do not require Australian citizenship.': False,
            'Applicants must be an Australian Citizen/Permanent Resident or have an appropriate Australian work visa or work entitlements.': False,
            'Australian citizens, PR or unrestricted Australian work rights accepted.': False,
            'Equal opportunity regardless of citizenship, gender or race.': False,
            'Experience designing citizen, customer and self-service platforms.': False,
            'PR reviews and CI/CD are essential.': False,
            # Permanent work rights exclude a temporary visa; "permanent" must describe the rights, not the role.
            'To be considered for this position, candidates must be legally authorised to work in Australia on a permanent basis without any restrictions.': True,
            'As these are ongoing (permanent) roles, you will require permanent work rights in Australia to be considered': True,
            'Permanent working rights in Australia': True,
            'This role requires permanent, unrestricted work rights in Australia.': True,
            'You must have the right to work in Australia permanently.': True,
            'Permanent work rights are preferred.': False,
            'You must hold permanent work rights or a valid work visa.': False,
            'This is a permanent role and you must have full working rights in Australia.': False,
            'Applicants must have full, unrestricted working rights in Australia or New Zealand': False,
            'Conduct root cause analyses, driving permanent resolutions and preventative actions': False,
        }
        with connect() as conn:
            for text, expected in cases.items():
                with self.subTest(text=text):
                    self.assertEqual(conn.execute('SELECT public.requires_citizenship_pr(%s)', (text,)).fetchone()[0], expected)

    def test_a_flagged_posting_keeps_its_score(self):
        with connect() as conn:
            row = conn.execute(
                'SELECT id FROM linkedin_job_captures WHERE citizenship_pr_required AND NOT clearance_required AND NOT company_blacklisted LIMIT 1'
            ).fetchone()
            self.assertIsNotNone(row)
            with conn.transaction(force_rollback=True):
                required, score, details = conn.execute(
                    "UPDATE linkedin_job_captures SET match_score=86,match_details='Test rescore' WHERE id=%s RETURNING citizenship_pr_required,match_score,match_details",
                    row,
                ).fetchone()
                self.assertTrue(required)
                self.assertEqual(score, 86)
                self.assertEqual(details, 'Test rescore')

    def test_the_flag_follows_the_posting_text(self):
        with connect() as conn:
            row = conn.execute(
                'SELECT id FROM linkedin_job_captures WHERE citizenship_pr_required AND NOT clearance_required AND NOT company_blacklisted LIMIT 1'
            ).fetchone()
            self.assertIsNotNone(row)
            with conn.transaction(force_rollback=True):
                required = conn.execute(
                    "UPDATE linkedin_job_captures SET description='Java development. Valid work visas accepted.' WHERE id=%s RETURNING citizenship_pr_required",
                    row,
                ).fetchone()[0]
                self.assertFalse(required)


if __name__ == '__main__':
    unittest.main()
