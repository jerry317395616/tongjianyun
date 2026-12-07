import unittest
from unittest.mock import patch

from tongjianyun import education_fees
from tongjianyun.business_roles import DIRECTOR, FINANCE, STOCK


class FeeOperatorTests(unittest.TestCase):
    def test_administrator_is_not_scoped_even_when_frappe_returns_the_finance_role(self):
        with (
            patch.object(education_fees, "frappe") as api,
            patch.object(education_fees, "is_business_admin", return_value=False),
        ):
            api.session.user = "Administrator"
            api.get_roles.return_value = [DIRECTOR, FINANCE]

            self.assertFalse(education_fees._fee_operator())

    def test_school_finance_and_director_still_use_the_company_scope(self):
        with (
            patch.object(education_fees, "frappe") as api,
            patch.object(education_fees, "is_business_admin") as is_business_admin,
        ):
            api.session.user = "school-user@example.com"
            for role, expected in ((FINANCE, True), (DIRECTOR, True), (STOCK, False)):
                with self.subTest(role=role):
                    api.get_roles.return_value = [role]
                    is_business_admin.return_value = role == DIRECTOR
                    self.assertEqual(education_fees._fee_operator(), expected)
