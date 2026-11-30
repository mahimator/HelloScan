import unittest

from helloscan_crm import (
    ConsentRequiredError, CrmCompany, ScannedCompany, UserChoice,
    authorize_write, confirm_action, find_matches, prepare_action,
)


class MatchingTests(unittest.TestCase):
    def test_exact_name_and_domain(self):
        result = find_matches(
            ScannedCompany("Acme Technologies Ltd", "https://www.acme.com"),
            [CrmCompany("c1", "ACME Technologies Limited", "acme.com")],
        )
        self.assertIsNotNone(result.exact_match)
        self.assertGreaterEqual(result.exact_match.score, 0.99)

    def test_exact_tin_and_compatible_name(self):
        result = find_matches(
            ScannedCompany("Acme Technologies", tin="UG-TIN-123"),
            [CrmCompany("c1", "Acme Technologies Ltd", tin="UG TIN 123")],
        )
        self.assertIsNotNone(result.exact_match)

    def test_tin_conflict_blocks_exact(self):
        result = find_matches(
            ScannedCompany("Acme Technologies Ltd", "acme.com", "123"),
            [CrmCompany("c1", "Acme Technologies Limited", "acme.com", "999")],
        )
        self.assertIsNone(result.exact_match)
        self.assertIn("TIN differs", result.closest_match.conflicts)

    def test_name_only_is_not_exact(self):
        result = find_matches(
            ScannedCompany("Acme Technologies Ltd"),
            [CrmCompany("c1", "Acme Technologies Limited")],
        )
        self.assertIsNone(result.exact_match)
        self.assertIsNotNone(result.closest_match)

    def test_multiple_exact_candidates_are_ambiguous(self):
        result = find_matches(
            ScannedCompany("Acme Ltd", "acme.com"),
            [CrmCompany("c1", "Acme Ltd", "acme.com"),
             CrmCompany("c2", "Acme Ltd", "acme.com")],
        )
        self.assertIsNone(result.exact_match)

    def test_no_candidates(self):
        result = find_matches(ScannedCompany("Acme"), [])
        self.assertIsNone(result.closest_match)


class ConsentTests(unittest.TestCase):
    def test_existing_requires_inquiry(self):
        action = prepare_action(UserChoice.USE_EXISTING, client_id="c1")
        with self.assertRaises(ConsentRequiredError):
            confirm_action(action, confirmed=True)

    def test_decline_never_authorizes(self):
        action = prepare_action(UserChoice.USE_EXISTING, client_id="c1", inquiry_id="i1")
        decision = confirm_action(action, confirmed=False)
        with self.assertRaises(ConsentRequiredError):
            authorize_write(decision)

    def test_confirmed_existing_action_returns_intent(self):
        action = prepare_action(UserChoice.USE_EXISTING, client_id="c1", inquiry_id="i1")
        decision = confirm_action(action, confirmed=True)
        self.assertEqual(authorize_write(decision)["operation"], "use_existing")

    def test_new_record_requires_reviewed_payload_and_confirmation(self):
        with self.assertRaises(ValueError):
            prepare_action(UserChoice.CREATE_NEW)
        action = prepare_action(UserChoice.CREATE_NEW, payload={"company": "Acme"})
        decision = confirm_action(action, confirmed=True)
        self.assertEqual(authorize_write(decision)["operation"], "create_new")

    def test_manual_search_is_not_a_write(self):
        action = prepare_action(UserChoice.MANUAL_SEARCH)
        decision = confirm_action(action, confirmed=True)
        with self.assertRaises(ConsentRequiredError):
            authorize_write(decision)


if __name__ == "__main__":
    unittest.main()
