from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.osv import expression

from .bi_filter import MAX_OPTIONS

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

    filter_ids = fields.One2many("raytech.bi.dashboard.filter", "dashboard_id", string="Filters")
    refresh_interval = fields.Selection(
        [("0", "Never"), ("1", "Every minute"), ("5", "Every 5 minutes"), ("15", "Every 15 minutes"),
         ("30", "Every 30 minutes"), ("60", "Every hour")],
        string="Refresh Automatically", default="0", required=True,
        help="Reloads the numbers while the dashboard is open and visible.")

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
        copies = self.browse()
        for dashboard in self:
            vals = {"name": _("%s (copy)", dashboard.name), "user_id": self.env.uid, **(default or {})}
            new = super(BiDashboard, dashboard).copy(vals)
            # The filters of the copy belong to the widgets of the copy
            lines = dict(zip(dashboard._get_visible_lines(archived=True).ids, new.line_ids.sorted().ids))
            for item in dashboard.filter_ids:
                item.copy({
                    "dashboard_id": new.id,
                    "map_ids": [(0, 0, {"line_id": lines[link.line_id.id], "field_path": link.field_path})
                                for link in item.map_ids if link.line_id.id in lines],
                })
            copies |= new
        return copies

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
        lines = self._get_visible_lines()
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description or "",
            "user_id": self.env.uid,
            "refresh_interval": int(self.refresh_interval),
            "can_export": self.env.user.has_group("base.group_allow_export"),
            "filters": [{
                "id": item.id,
                "name": item.name,
                "type": item.filter_type,
                "default": item.default_value or None,
                "maps": {link.line_id.id: link.field_path for link in item.map_ids if link.line_id in lines},
            } for item in self.filter_ids],
            "lines": [{
                "id": line.id,
                "widget_id": line.widget_id.id,
                "name": line.widget_id.name,
                "chart_type": line.widget_id.chart_type,
                "model": line.widget_id.model_name if line.widget_id.chart_type != "text" else False,
                "width": line.width,
                "height": line.height,
            } for line in lines],
        }


    def _get_visible_lines(self, archived=False):
        """Widgets on the dashboard that the current user may see."""
        domain = [("dashboard_id", "=", self.id)]
        return self.env["raytech.bi.dashboard.line"].search(
            domain if archived else domain + [("widget_id.active", "=", True)])

    # ------------------------------------------------------------------
    # Filters
    # ------------------------------------------------------------------

    def save_filter(self, filter_id, vals):
        """Create or update a filter together with the widgets it applies to.

        :param filter_id: id of the filter, or False for a new one
        :param vals: name, filter_type, default_value, and maps: {line id: path of a field, or False}
        """
        self.ensure_one()
        self.check_access_rights("write")
        self.check_access_rule("write")
        Filter = self.env["raytech.bi.dashboard.filter"]
        values = {key: vals[key] for key in ("name", "filter_type", "default_value") if key in vals}
        lines = self._get_visible_lines()
        if filter_id:
            item = Filter.search([("id", "=", filter_id), ("dashboard_id", "=", self.id)])
            if not item:
                raise UserError(_("This filter does not exist any more."))
            # Widgets the user cannot see keep their field, unless it is of the wrong type now
            links = item.map_ids if values.get("filter_type", item.filter_type) == item.filter_type \
                else item.sudo().map_ids
            links.filtered(lambda link: link.line_id in lines or links.env.su).unlink()
            item.write(values)
        else:
            sequence = max(self.filter_ids.mapped("sequence"), default=0) + 1
            item = Filter.create({**values, "dashboard_id": self.id, "sequence": sequence})
        maps = vals.get("maps") or {}
        for line in lines:
            if maps.get(str(line.id)):  # the field must exist and be readable for this user
                Filter._resolve_path(line.widget_id.model_name, maps[str(line.id)])
        self.env["raytech.bi.dashboard.filter.map"].create([
            {"filter_id": item.id, "line_id": line.id, "field_path": maps[str(line.id)]}
            for line in lines if maps.get(str(line.id))])
        return item.id

    def remove_filter(self, filter_id):
        self.ensure_one()
        self.check_access_rights("write")
        self.check_access_rule("write")
        self.env["raytech.bi.dashboard.filter"].search([
            ("id", "=", filter_id), ("dashboard_id", "=", self.id)]).unlink()

    def get_filter_options(self, maps, search=""):
        """Values to choose from in a text filter, collected from the fields it is connected to."""
        self.ensure_one()
        self.check_access_rights("read")
        self.check_access_rule("read")
        options, done = set(), set()
        for line in self._get_visible_lines():
            path = maps.get(str(line.id))
            if path and (line.widget_id.model_name, path) not in done:
                done.add((line.widget_id.model_name, path))
                options.update(self.env["raytech.bi.dashboard.filter"]._get_options(line.widget_id, path, search))
        return sorted(options, key=str.lower)[:MAX_OPTIONS]


class BiDashboardLine(models.Model):
    _name = "raytech.bi.dashboard.line"
    _description = "Widget on a BI Dashboard"
    _order = "sequence, id"
    _rec_name = "widget_id"

    dashboard_id = fields.Many2one("raytech.bi.dashboard", required=True, ondelete="cascade", index=True)
    widget_id = fields.Many2one("raytech.bi.widget", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=100)
    width = fields.Selection(
        [("3", "One quarter"), ("4", "One third"), ("6", "Half"), ("8", "Two thirds"), ("12", "Full width")],
        default="6", required=True)
    height = fields.Selection(
        [("tiny", "Very low"), ("small", "Low"), ("medium", "Medium"), ("large", "High")],
        default="medium", required=True)

    _sql_constraints = [
        ("widget_once", "UNIQUE(dashboard_id, widget_id)", "This widget is already on the dashboard."),
    ]

    # ------------------------------------------------------------------
    # Data, with the filters of the dashboard
    # ------------------------------------------------------------------

    def _open_widget(self):
        self.ensure_one()
        self.check_access_rights("read")
        self.check_access_rule("read")
        self.widget_id._check_can_view()
        return self.widget_id

    def get_data(self, values=None):
        """Data of the widget on this dashboard.

        :param values: {filter id: value} as chosen by the viewer
        """
        widget = self._open_widget()
        return widget._run_or_error(lambda: widget._get_data(self._get_filters(values)))

    def get_events(self, date_from, date_to, values=None):
        widget = self._open_widget()
        return widget._run_or_error(lambda: widget._get_events(date_from, date_to, self._get_filters(values)))

    def _get_export(self, values=None):
        """:return: (name, labels of the columns, rows)"""
        if not self.env.user.has_group("base.group_allow_export"):
            raise AccessError(_("You are not allowed to export data. Ask an administrator for the export right."))
        widget = self._open_widget()
        return (widget.name, *widget._get_table(self._get_filters(values)))

    def _get_filters(self, values):
        """What the chosen filter values mean for this widget.

        :return: {"domain": conditions on the records,
                  "dates": range of days that replaces the own period of a number, or None}
        """
        self.ensure_one()
        result = {"domain": [], "dates": None}
        widget = self.widget_id
        if not values or widget.chart_type == "text":
            return result
        domains = []
        for link in self.env["raytech.bi.dashboard.filter.map"].search([("line_id", "=", self.id)]):
            item = link.filter_id
            value = item._clean_value(item.filter_type, values.get(str(item.id)))
            if not value:
                continue
            if item.filter_type == "date" and widget.chart_type in ("kpi", "gauge") \
                    and widget.period and widget.date_id.name == link.field_path and not result["dates"]:
                result["dates"] = item._get_dates(value)
                continue
            domains.append(item._get_domain(widget.model_name, link.field_path, value))
        result["domain"] = expression.AND(domains) if domains else []
        return result
