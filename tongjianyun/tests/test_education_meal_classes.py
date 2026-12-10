from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tongjianyun import education_meal_classes as classes, hooks


class DefaultClassTests(TestCase):
    def test_install_upgrade_and_wizard_provision_ordinary_schools(self):
        handler = f"{classes.__name__}.install_default_classes"
        for steps in (hooks.after_install, hooks.after_migrate, hooks.setup_wizard_success):
            self.assertIn(handler, steps)
        with (patch.object(classes, "frappe") as api,
              patch.object(classes, "_provision_company") as provision):
            api.get_all.return_value = ["清荷幼儿园"]
            classes.install_default_classes()
            self.assertEqual(api.get_all.call_args.kwargs["filters"], {"is_group": 0})
            provision.assert_called_once_with("清荷幼儿园")

    def test_new_school_is_seeded_once_outside_the_setup_wizard(self):
        self.assertIn(f"{classes.__name__}.on_company_created", hooks.doc_events["Company"]["on_update"])
        with (patch.object(classes, "frappe") as api,
              patch.object(classes, "_provision_company") as provision):
            for inserting, group, wizard in [(True, False, True), (True, True, False),
                                             (False, False, False), (True, False, False)]:
                api.flags.in_setup_wizard = wizard
                doc = SimpleNamespace(name="清荷幼儿园", is_group=group, flags=SimpleNamespace(in_insert=inserting))
                classes.on_company_created(doc)
            provision.assert_called_once_with("清荷幼儿园")
