import base64
import json

from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from .common import BiCommon


@tagged("post_install", "-at_install")
class TestTransfer(BiCommon, HttpCase):

    def dashboard(self, *widgets, **vals):
        return self.env["raytech.bi.dashboard"].create({
            "name": "Design", "line_ids": [(0, 0, {"widget_id": widget.id, "sequence": index})
                                           for index, widget in enumerate(widgets)], **vals})

    def load(self, design, user=None):
        """Import a design the way it comes out of a file."""
        Dashboard = self.env["raytech.bi.dashboard"].with_user(user or self.env.user)
        return Dashboard._import_file(json.dumps(design).encode())

    def test_everything_survives(self):
        name, country, lat = (self.field(name) for name in ("name", "country_id", "partner_latitude"))
        date = self.field("x_date")
        widgets = [
            self.make(name="Pivot", chart_type="pivot", column_id=date, column_interval="quarter", **self.lat()),
            self.make(name="Bubble", chart_type="bubble", aggregator2="sum", measure2_id=lat, aggregator3="avg",
                      measure3_id=lat, access_type="all"),
            self.make(name="Gauge", chart_type="gauge", target_value=8.5, period="year", date_id=date,
                      higher_is_better=False),
            self.make(name="List", chart_type="list", order_id=name, order_desc=False, row_limit=3,
                      field_ids=[(0, 0, {"field_id": country, "sequence": 1}), (0, 0, {"field_id": name, "sequence": 0})]),
            self.make(name="Calendar", chart_type="calendar", date_id=date),
            self.env["raytech.bi.widget"].create({"name": "Text", "chart_type": "text", "text_content": "Hé\nyou"}),
        ]
        dashboard = self.dashboard(*widgets, description="About", refresh_interval="15")
        lines = dashboard.line_ids
        lines[0].write({"width": "12", "height": "large"})
        dashboard.save_filter(False, {"name": "Date", "filter_type": "date", "default_value": {"preset": "this_year"},
                                      "maps": {str(lines[0].id): "x_date", str(lines[3].id): "create_date"}})
        dashboard.save_filter(False, {"name": "Country", "filter_type": "text",
                                      "maps": {str(lines[1].id): "country_id.name"}})
        self.env.invalidate_all()  # read the columns of the list in their order
        design = dashboard._export_design()
        new, problems = self.load(design, self.user_a)
        self.assertEqual(problems, [])
        self.assertEqual(new._export_design(), design)
        self.assertFalse(new.line_ids.widget_id & dashboard.line_ids.widget_id)
        self.assertEqual(new.line_ids.widget_id.user_id, self.user_a)
        self.assertEqual(new.user_id, self.user_a)
        self.assertEqual(new.line_ids[3].widget_id._export_design()["columns"], ["name", "country_id"])
        for old_line, new_line in zip(lines, new.line_ids):
            self.assertEqual(old_line.get_data(), new_line.get_data())
            self.assertNotIn("error", new_line.get_data())

    def test_settings_of_another_type_stay_behind(self):
        widget = self.make(chart_type="kpi", column_id=self.field("type"))
        design = widget._export_design()
        self.assertEqual(design["fields"], {})

    def test_shared_widget_and_several_dashboards(self):
        widget = self.make()
        both = self.dashboard(widget) | self.dashboard(widget, name="Second")
        design = both._export_design()
        self.assertEqual(len(design["widgets"]), 1)
        new, problems = self.load(design)
        self.assertEqual((problems, new.mapped("name")), ([], ["Design", "Second"]))
        self.assertEqual(len(new.line_ids.widget_id), 1)

    def test_records_in_a_filter(self):
        partner, tag = self.partners[0], self.tags[0]
        domain = (f"['|', ('country_id', 'in', [{self.country_id.id}, {self.country_sg.id}]), '|', "
                  f"('category_id', '=', {tag.id}), '&', ('id', '!=', {partner.id}), "
                  f"('partner_latitude', '>', {tag.id})]")
        design = self.dashboard(self.make(domain=domain))._export_design()
        self.assertEqual(len(design["widgets"][0]["records"]), 4)
        # The same database: nothing changes, not even the way it is written
        new, problems = self.load(design)
        self.assertEqual((new.line_ids.widget_id.domain, problems), (domain, []))

        # Another database: the same records have other ids there
        text = json.dumps(design)
        shift = {self.country_id.id: 900001, self.country_sg.id: 900002, tag.id: 900003, partner.id: 900004}
        other = json.loads(text)
        for record in other["widgets"][0]["records"]:
            record["id"] = shift[record["id"]]
        other["widgets"][0]["domain"] = (
            "['|', ('country_id', 'in', [900001, 900002]), '|', ('category_id', '=', 900003), '&', "
            f"('id', '!=', 900004), ('partner_latitude', '>', {tag.id})]")
        new, problems = self.load(other)
        self.assertEqual((new.line_ids.widget_id.domain, problems), (domain, []))

        # Two records with this name: choosing one would be a guess
        self.env["res.partner"].create({"name": partner.name})
        new, problems = self.load(other)
        self.assertEqual(len(problems), 1)
        self.assertIn(partner.name, problems[0])
        self.assertIn("('id', '!=', -1)", new.line_ids.widget_id.domain)
        self.assertNotIn("error", new.line_ids.get_data())

    def test_nested_and_computed_filters(self):
        Widget = self.env["raytech.bi.widget"]
        for domain, expected in (
            (f"[('child_ids', 'any', [('country_id', '=', {self.country_id.id})])]", [("res.country", self.country_id.id)]),
            (f"[('parent_id.country_id', 'child_of', {self.country_id.id})]", [("res.country", self.country_id.id)]),
            ("[('user_id', '=', uid), ('is_company', '=', True), ('color', '=', 3), ('name', 'in', ['a', 'b', 'c'])]", []),
            ("[('create_date', '>', context_today() - relativedelta(days=7))]", []),
        ):
            widget = Widget.new(self.widget_vals(domain=domain))
            source, records = widget._export_domain()
            self.assertEqual(source, domain)
            self.assertEqual([(record["model"], record["id"]) for record in records], expected)

    def test_what_does_not_fit_is_reported(self):
        dashboard = self.dashboard(self.make(name="Good"), self.make(name="No model"), self.make(name="No field"),
                                   self.make(name="Bad value"))
        maps = {str(line.id): "country_id" for line in dashboard.line_ids}
        dashboard.save_filter(False, {"name": "Country", "filter_type": "text", "maps": maps})
        design = dashboard._export_design()
        good, no_model, no_field, bad_value = design["widgets"]
        no_model.update(model="x_not_here", model_label="Spaceship", app="space")
        no_field["fields"]["groupby_id"] = "x_not_here"
        bad_value["row_limit"] = 100000
        good["groups"] = [{"xmlid": "not.here", "name": "Pilots"}]
        design["dashboards"][0]["filters"][0]["fields"][0]["field"] = "x_not_here"
        with mute_logger("odoo.sql_db"):
            new, problems = self.load(design)
        self.assertEqual(new.line_ids.widget_id.mapped("name"), ["Good"])
        self.assertEqual(len(problems), 5)
        for word in ("Spaceship", "space", "x_not_here", "Bad value", "Pilots", "not connected"):
            self.assertIn(word, "\n".join(problems))
        self.assertFalse(new.filter_ids.map_ids)

        design["widgets"].remove(good)
        count = self.env["raytech.bi.dashboard"].search_count([])
        with self.assertRaisesRegex(UserError, "Spaceship"), mute_logger("odoo.sql_db"):
            self.load(design)
        self.assertEqual(self.env["raytech.bi.dashboard"].search_count([]), count)

    def test_other_files_are_refused(self):
        design = self.dashboard(self.make())._export_design()
        for content in (b"", b"PK\x03\x04", b"[]", b"{}", b'"text"', b"[" * 100000,
                        json.dumps({**design, "format_version": 2}).encode(),
                        json.dumps({**design, "dashboards": [1]}).encode(),
                        json.dumps({**design, "widgets": {"a": 1}}).encode()):
            with self.assertRaises(UserError), self.env.cr.savepoint():
                self.env["raytech.bi.dashboard"]._import_file(content)

    def test_a_file_cannot_give_more_rights(self):
        design = self.dashboard(self.make())._export_design()
        design["widgets"][0].update(user_id=self.admin.id, id=1, active=False)
        design["dashboards"][0].update(show_in_menu=True, user_id=self.admin.id)
        new, _problems = self.load(design, self.user_a)
        self.assertEqual((new.line_ids.widget_id.user_id, new.user_id), (self.user_a, self.user_a))
        self.assertFalse(new.menu_id)
        with self.assertRaises(AccessError):
            self.load(design, self.outsider)

    def test_groups(self):
        group = self.env.ref("base.group_partner_manager")
        design = self.dashboard(self.make(group_ids=[(4, group.id)]))._export_design()
        new, problems = self.load(design, self.user_a)
        self.assertEqual((new.line_ids.widget_id.sudo().group_ids, problems), (group, []))

    def test_only_visible_widgets_are_exported(self):
        dashboard = self.dashboard(self.make(name="Private"), self.make(name="Shared", access_type="all"))
        maps = {str(line.id): "country_id" for line in dashboard.line_ids}
        dashboard.save_filter(False, {"name": "Country", "filter_type": "text", "maps": maps})
        design = dashboard.with_user(self.user_b)._export_design()
        self.assertEqual([widget["name"] for widget in design["widgets"]], ["Shared"])
        self.assertEqual(len(design["dashboards"][0]["filters"][0]["fields"]), 1)
        with self.assertRaises(AccessError):
            dashboard.with_user(self.outsider)._export_design()

    def test_download_and_import_screen(self):
        dashboard = self.dashboard(self.make(access_type="all"))
        self.user_b.password = "bi_b_password"
        self.authenticate("bi_b", "bi_b_password")
        response = self.url_open(dashboard.action_export()["url"])
        self.assertEqual(response.status_code, 200)
        self.assertIn("Design.json", response.headers["Content-Disposition"])
        Import = self.env["raytech.bi.dashboard.import"].with_user(self.user_b)
        action = Import.create({"file": base64.b64encode(response.content).decode()}).action_import()
        new = self.env["raytech.bi.dashboard"].browse(action["context"]["active_id"])
        self.assertEqual((new.name, new.user_id), ("Design", self.user_b))

        design = json.loads(response.content)
        design["widgets"].append({**design["widgets"][0], "number": 2, "name": "Lost", "model": "x_not_here"})
        wizard = Import.create({"file": base64.b64encode(json.dumps(design).encode()).decode()})
        self.assertEqual(wizard.action_import()["res_id"], wizard.id)
        self.assertIn("Lost", wizard.problems)
        self.assertEqual(wizard.action_open()["context"]["active_id"], wizard.dashboard_ids.id)

        self.assertEqual(self.url_open("/raytech_bi_dashboard/dashboard/export?ids=x").status_code, 400)
