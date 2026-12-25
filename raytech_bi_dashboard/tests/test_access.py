from odoo.exceptions import AccessError
from odoo.tests import tagged

from .common import BiCommon


@tagged("post_install", "-at_install")
class TestAccess(BiCommon):

    def test_user_creates_and_updates_but_cannot_delete(self):
        widget = self.make(self.user_a)
        widget.name = "Renamed"
        with self.assertRaises(AccessError):
            widget.unlink()
        dashboard = self.env["raytech.bi.dashboard"].with_user(self.user_a).create({
            "name": "D", "line_ids": [(0, 0, {"widget_id": widget.id})]})
        dashboard.name = "D2"
        with self.assertRaises(AccessError):
            dashboard.unlink()
        # taking a widget off a dashboard is an update, not a deletion of the widget
        dashboard.line_ids = [(2, dashboard.line_ids.id)]
        self.assertTrue(widget.exists())

    def test_admin_deletes(self):
        widget = self.make(self.user_a)
        dashboard = self.env["raytech.bi.dashboard"].with_user(self.user_a).create({
            "name": "D", "line_ids": [(0, 0, {"widget_id": widget.id})]})
        widget.with_user(self.admin).unlink()
        self.assertFalse(dashboard.line_ids.exists())
        dashboard.with_user(self.admin).unlink()

    def test_widget_is_private_until_shared(self):
        widget = self.make(self.user_a)
        other = widget.with_user(self.user_b)
        Widget = other.browse()
        self.assertNotIn(widget.id, Widget.search([]).ids)
        with self.assertRaises(AccessError):
            other.get_data()
        widget.user_ids = [(4, self.user_b.id)]
        self.assertIn(widget.id, Widget.search([]).ids)
        self.assertEqual(other.get_data()["grand_total"], 4)
        other.name = "Updated by B"
        widget.user_ids = [(5,)]
        with self.assertRaises(AccessError):
            other.get_data()
        widget.access_type = "all"
        self.assertEqual(other.get_data()["grand_total"], 4)

    def test_share_with_group(self):
        group = self.env["res.groups"].create({"name": "BI Team", "user_ids": [(4, self.user_b.id)]})
        widget = self.make(self.user_a)
        other = widget.with_user(self.user_b)
        dashboard = self.env["raytech.bi.dashboard"].create({
            "name": "D", "line_ids": [(0, 0, {"widget_id": widget.id})]})
        with self.assertRaises(AccessError):
            other.get_data()
        widget.group_ids = [(4, group.id)]
        self.assertEqual(other.get_data()["grand_total"], 4)
        self.assertEqual(len(dashboard.with_user(self.user_b).get_dashboard()["lines"]), 1)
        with self.assertRaises(AccessError):
            other.group_ids = [(5,)]

    def test_only_owner_or_admin_changes_access(self):
        widget = self.make(self.user_a, user_ids=[(6, 0, self.user_b.ids)])
        for vals in ({"access_type": "all"}, {"user_ids": [(5,)]}, {"user_id": self.user_b.id}):
            with self.assertRaises(AccessError):
                widget.with_user(self.user_b).write(vals)
        with self.assertRaises(AccessError):
            widget.user_id = self.user_b
        with self.assertRaises(AccessError):
            self.make(self.user_a, user_id=self.user_b.id)
        widget.with_user(self.admin).user_id = self.user_b

    def test_dashboard_hides_inaccessible_widgets(self):
        private, shared = self.make(self.user_a), self.make(self.user_a, access_type="all")
        dashboard = self.env["raytech.bi.dashboard"].with_user(self.user_a).create({
            "name": "D", "line_ids": [(0, 0, {"widget_id": w.id}) for w in private | shared]})
        self.assertEqual(len(dashboard.get_dashboard()["lines"]), 2)
        seen = dashboard.with_user(self.user_b)
        seen.invalidate_recordset()
        self.assertEqual([line["widget_id"] for line in seen.get_dashboard()["lines"]], shared.ids)
        self.assertEqual(seen.widget_count, 1)
        # B can still work with the dashboard form
        seen.web_read({"name": {}, "line_ids": {"fields": {"widget_id": {"fields": {"display_name": {}}}}}})
        with self.assertRaises(AccessError):
            seen.write({"line_ids": [(0, 0, {"widget_id": self.make(self.user_a).id})]})

    def test_viewer_rights_apply_to_data(self):
        self.env["ir.access"].create({
            "name": "B sees Singapore only", "model_id": self.model.id, "operation": "crud",
            "domain": f"[('ref', '=', 'bi-test'), ('country_id', '=', {self.country_sg.id})]"
                            " if user.login == 'bi_b' else [(1, '=', 1)]",
        })
        widget = self.make(self.user_a, access_type="all")
        self.assertEqual(widget.get_data()["grand_total"], 4)
        self.assertEqual(widget.with_user(self.user_b).get_data()["grand_total"], 1)

    def test_model_without_access(self):
        param = self.env["ir.model"]._get("ir.config_parameter")
        widget = self.env["raytech.bi.widget"].create({
            "name": "Secret", "model_id": param.id, "access_type": "all",
            "groupby_id": self.env["ir.model.fields"]._get("ir.config_parameter", "key").id})
        self.assertTrue(widget.get_data()["rows"])
        self.assertEqual(list(widget.with_user(self.user_b).get_data()), ["error"])

    def test_no_role_no_access(self):
        widget = self.make(access_type="all")
        with self.assertRaises(AccessError):
            widget.with_user(self.outsider).get_data()
        with self.assertRaises(AccessError):
            widget.with_user(self.outsider).preview_data({})
