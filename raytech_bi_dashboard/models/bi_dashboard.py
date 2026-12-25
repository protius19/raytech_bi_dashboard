from odoo import _, api, fields, models
from odoo.exceptions import AccessError

MENU_FIELDS = {"show_in_menu", "menu_name", "menu_parent_id", "menu_sequence"}


class BiDashboard(models.Model):
    _name = "raytech.bi.dashboard"
    _description = "BI Dashboard"
    _order = "sequence, name, id"

    name = fields.Char(required=True, translate=True)
    description = fields.Char(translate=True)
    active = fields.Boolean(default=True)
    sequence = fields.Integer(default=10)
    user_id = fields.Many2one("res.users", string="Created By", default=lambda self: self.env.user, readonly=True)
    line_ids = fields.One2many("raytech.bi.dashboard.line", "dashboard_id", string="Widgets", copy=True)
    widget_count = fields.Integer(compute="_compute_widget_count")

    show_in_menu = fields.Boolean(string="Show in Menu", copy=False)
    menu_name = fields.Char(string="Menu Label", copy=False, help="Leave empty to use the dashboard name.")
    menu_parent_id = fields.Many2one(
        "ir.ui.menu", string="Parent Menu", copy=False, ondelete="set null",
        default=lambda self: self.env.ref("raytech_bi_dashboard.menu_bi_root", raise_if_not_found=False),
        help="Where the menu appears. Leave empty to show the dashboard as its own app.")
    menu_sequence = fields.Integer(default=50, copy=False)
    menu_id = fields.Many2one("ir.ui.menu", string="Menu", readonly=True, copy=False, ondelete="set null")
    action_id = fields.Many2one("ir.actions.client", readonly=True, copy=False, ondelete="set null",
                                groups="base.group_system")

    @api.depends("line_ids")
    @api.depends_context("uid")
    def _compute_widget_count(self):
        counts = dict(self.env["raytech.bi.dashboard.line"]._read_group(
            [("dashboard_id", "in", self.ids), ("widget_id.active", "=", True)], ["dashboard_id"], ["__count"]))
        for dashboard in self:
            dashboard.widget_count = counts.get(dashboard._origin, 0)

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    def _check_menu_rights(self):
        if not self.env["raytech.bi.widget"]._is_bi_admin():
            raise AccessError(_("Only a BI administrator can add dashboards to the menu."))

    @api.model_create_multi
    def create(self, vals_list):
        if any(vals.get("show_in_menu") for vals in vals_list):
            self._check_menu_rights()
        dashboards = super().create(vals_list)
        dashboards._sync_menu()
        return dashboards

    def write(self, vals):
        if MENU_FIELDS & vals.keys():
            self._check_menu_rights()
        result = super().write(vals)
        if (MENU_FIELDS | {"name", "active"}) & vals.keys():
            self._sync_menu()
        return result

    def unlink(self):
        self.check_access_rights("unlink")
        self.check_access_rule("unlink")
        self._remove_menu()
        return super().unlink()

    def copy(self, default=None):
        self.ensure_one()
        default = dict(default or {})
        default.setdefault("name", _("%s (copy)", self.name))
        default.setdefault("user_id", self.env.uid)
        return super().copy(default)

    # ------------------------------------------------------------------
    # Menu
    # ------------------------------------------------------------------

    def _sync_menu(self):
        """Create, update or remove the menu item of each dashboard."""
        for dashboard in self.sudo():
            if not dashboard.show_in_menu:
                dashboard._remove_menu()
                continue
            label = dashboard.menu_name or dashboard.name
            if not dashboard.action_id:
                dashboard.action_id = self.env["ir.actions.client"].sudo().create({
                    "name": label,
                    "tag": "raytech_bi_dashboard.dashboard",
                    "params": {"dashboard_id": dashboard.id},
                })
            elif dashboard.action_id.name != label:
                dashboard.action_id.name = label
            parent = dashboard.menu_parent_id
            vals = {
                "name": label,
                "parent_id": parent.id,
                "sequence": dashboard.menu_sequence,
                "active": dashboard.active,
                "action": f"ir.actions.client,{dashboard.action_id.id}",
                "groups_id": [(6, 0, self.env.ref("raytech_bi_dashboard.group_bi_user").ids)],
                "web_icon": False if parent else "raytech_bi_dashboard,static/description/icon.png",
            }
            if dashboard.menu_id:
                dashboard.menu_id.write(vals)
            else:
                dashboard.menu_id = self.env["ir.ui.menu"].sudo().create(vals)

    def _remove_menu(self):
        for dashboard in self.sudo():
            menu, action = dashboard.menu_id, dashboard.action_id
            if menu:
                menu.unlink()
            if action:
                action.unlink()

    # ------------------------------------------------------------------
    # Client
    # ------------------------------------------------------------------

    def action_open(self):
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id("raytech_bi_dashboard.action_bi_dashboard_open")
        action["name"] = action["display_name"] = self.name
        action["context"] = {"active_id": self.id}
        return action

    def get_dashboard(self):
        """Layout of the dashboard, with only the widgets the current user may see."""
        self.ensure_one()
        self.check_access_rights("read")
        self.check_access_rule("read")
        lines = self.env["raytech.bi.dashboard.line"].search([
            ("dashboard_id", "=", self.id), ("widget_id.active", "=", True)])
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description or "",
            "lines": [{
                "id": line.id,
                "widget_id": line.widget_id.id,
                "name": line.widget_id.name,
                "chart_type": line.widget_id.chart_type,
                "width": line.width,
                "height": line.height,
            } for line in lines],
        }


class BiDashboardLine(models.Model):
    _name = "raytech.bi.dashboard.line"
    _description = "Widget on a BI Dashboard"
    _order = "sequence, id"
    _rec_name = "widget_id"

    dashboard_id = fields.Many2one("raytech.bi.dashboard", required=True, ondelete="cascade", index=True)
    widget_id = fields.Many2one("raytech.bi.widget", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=100)
    width = fields.Selection(
        [("3", "One quarter"), ("4", "One third"), ("6", "Half"), ("8", "Two thirds"), ("12", "Full width")], default="6", required=True)
    height = fields.Selection(
        [("tiny", "Very low"), ("small", "Low"), ("medium", "Medium"), ("large", "High")], default="medium", required=True)

    _sql_constraints = [
        ("widget_once", "UNIQUE(dashboard_id, widget_id)", "This widget is already on the dashboard."),
    ]
