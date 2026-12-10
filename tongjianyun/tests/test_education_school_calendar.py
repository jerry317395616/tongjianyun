from datetime import date
from unittest import TestCase

from tongjianyun import hooks
from tongjianyun.setup import education_school_calendar as calendar


class DefaultCalendarTests(TestCase):
    def test_calendar_runs_before_roster_in_all_setup_paths(self):
        for steps in (hooks.after_install, hooks.after_migrate, hooks.setup_wizard_success):
            self.assertLess(steps.index(f"{calendar.__name__}.install_default_calendars"),
                            steps.index("tongjianyun.education_meal_classes.install_default_classes"))
        company_hooks = hooks.doc_events["Company"]["on_update"]
        self.assertLess(company_hooks.index(f"{calendar.__name__}.on_company_created"),
                        company_hooks.index("tongjianyun.education_meal_classes.on_company_created"))

    def test_calendar_at_summer_rollover(self):
        self.assertEqual(calendar.default_year_dates(date(2027, 7, 1)), (date(2026, 9, 1), date(2027, 7, 1)))
        self.assertEqual(calendar.default_year_dates(date(2027, 7, 2)), (date(2027, 9, 1), date(2028, 7, 1)))
        self.assertEqual(list(calendar.default_term_dates(*calendar.default_year_dates(date(2026, 12, 10)))), [
            ("秋季学期", date(2026, 9, 1), date(2027, 1, 31)),
            ("春季学期", date(2027, 3, 1), date(2027, 7, 1)),
        ])

    def test_defaults_fit_existing_academic_year(self):
        self.assertEqual(list(calendar.default_term_dates(date(2027, 1, 5), date(2027, 6, 25))), [
            ("秋季学期", date(2027, 1, 5), date(2027, 1, 31)),
            ("春季学期", date(2027, 3, 1), date(2027, 6, 25)),
        ])
