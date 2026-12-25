from odoo.exceptions import AccessError
from odoo.tests import tagged

from odoo.addons.raytech_bi_dashboard import uninstall_hook

from .common import BiCommon


@tagged("post_install", "-at_install")
class TestMenu(BiCommon):

    def make_dashboard(self, **vals):
        return self.env["raytech.bi.dashboard"].with_user(self.admin).create(
            {"name": "Sales", "show_in_menu": True, **vals})

    def test_menu_follows_dashboard(self):
        dashboard = self.make_dashboard()
        menu = dashboard.menu_id.sudo()
        self.assertEqual(menu.name, "Sales")
        self.assertEqual(menu.parent_id, self.env.ref("raytech_bi_dashboard.menu_bi_root"))
        self.assertEqual(menu.action.tag, "raytech_bi_dashboard.dashboard")
        self.assertEqual(menu.action.params, {"dashboard_id": dashboard.id})
        dashboard.name = "Sales 2026"
        self.assertEqual(menu.name, "Sales 2026")
        dashboard.menu_name = "Short"
        self.assertEqual(menu.name, "Short")
        dashboard.menu_parent_id = False
        self.assertFalse(menu.parent_id)
        self.assertTrue(menu.web_icon_data)
        dashboard.active = False
        self.assertFalse(menu.active)
        dashboard.active = True
        action = menu.action
        dashboard.show_in_menu = False
        self.assertFalse(menu.exists() or action.exists())

    def test_menu_is_visible_to_bi_users_only(self):
        menu = self.make_dashboard().menu_id
        Menu = self.env["ir.ui.menu"]
        self.assertIn(menu.id, Menu.with_user(self.user_b)._visible_menu_ids())
        self.assertNotIn(menu.id, Menu.with_user(self.outsider)._visible_menu_ids())

    def test_user_cannot_touch_the_menu(self):
        Dashboard = self.env["raytech.bi.dashboard"].with_user(self.user_a)
        with self.assertRaises(AccessError):
            Dashboard.create({"name": "X", "show_in_menu": True})
        with self.assertRaises(AccessError):
            Dashboard.create({"name": "X"}).show_in_menu = True
        # but may rename a dashboard that has a menu item
        dashboard = self.make_dashboard()
        dashboard.with_user(self.user_a).name = "Renamed"
        self.assertEqual(dashboard.menu_id.sudo().name, "Renamed")

    def test_delete_and_uninstall_leave_nothing(self):
        dashboard = self.make_dashboard()
        menu, action = dashboard.menu_id.sudo(), dashboard.sudo().action_id
        with self.assertRaises(AccessError):
            dashboard.with_user(self.user_a).unlink()
        self.assertTrue(menu.exists())
        dashboard.unlink()
        self.assertFalse(menu.exists() or action.exists())
        dashboard = self.make_dashboard(active=False)
        menu, action = dashboard.menu_id.sudo(), dashboard.sudo().action_id
        uninstall_hook(self.env)
        self.assertFalse(menu.exists() or action.exists())

    def test_copy_has_no_menu(self):
        copy = self.make_dashboard().copy()
        self.assertFalse(copy.show_in_menu or copy.menu_id)

    def test_open_action(self):
        dashboard = self.make_dashboard()
        action = dashboard.with_user(self.user_b).action_open()
        self.assertEqual((action["tag"], action["context"]), ("raytech_bi_dashboard.dashboard", {"active_id": dashboard.id}))
