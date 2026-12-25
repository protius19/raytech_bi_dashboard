from datetime import date

from freezegun import freeze_time

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import BiCommon


@tagged("post_install", "-at_install")
class TestFilters(BiCommon):

    def dashboard(self, *widgets, user=None):
        env = self.env(user=user) if user else self.env
        return env["raytech.bi.dashboard"].create({
            "name": "D", "line_ids": [(0, 0, {"widget_id": widget.id, "sequence": index})
                                      for index, widget in enumerate(widgets)]})

    def names(self, filter_type, path, value, **vals):
        """Names of the test partners that pass one filter."""
        widget = self.make(chart_type="list", row_limit=100, order_id=self.field("name"), order_desc=False,
                           field_ids=[(0, 0, {"field_id": self.field("name")})], **vals)
        dashboard = self.dashboard(widget)
        line = dashboard.line_ids
        filter_id = dashboard.save_filter(False, {
            "name": "F", "filter_type": filter_type, "maps": {str(line.id): path}})
        data = line.get_data({str(filter_id): value})
        self.assertNotIn("error", data)
        return " ".join(record["name"] for record in data["records"])

    @freeze_time("2026-04-06 03:00:00")
    def test_date(self):
        for value, expected in (
            ({"preset": "this_year"}, "P1 P2 P3"),
            ({"preset": "last_quarter"}, "P1 P2"),
            ({"preset": "this_month"}, "P3"),
            ({"preset": "yesterday"}, "P3"),
            ({"preset": "today"}, ""),
            ({"preset": "last_7_days"}, "P3"),
            ({"from": "2026-01-10", "to": "2026-01-20"}, "P1 P2"),
            ({"from": "2026-01-11", "to": None}, "P2 P3"),
            ({"from": "", "to": "2026-01-19"}, "P1"),
            ({"from": None, "to": None}, "P1 P2 P3 P4"),
            (None, "P1 P2 P3 P4"),
        ):
            with self.subTest(value=value):
                self.assertEqual(self.names("date", "x_date", value), expected)

    def test_datetime_uses_the_day_of_the_viewer(self):
        for partner, moment in zip(self.partners, ("2026-04-10 16:59:00", "2026-04-10 17:01:00",
                                                   "2026-04-11 16:59:00", "2026-04-11 17:01:00")):
            self.env.cr.execute("UPDATE res_partner SET create_date = %s WHERE id = %s", [moment, partner.id])
        self.partners.invalidate_recordset()
        self.assertEqual(self.names("date", "create_date", {"from": "2026-04-11", "to": "2026-04-11"}), "P2 P3")

    def test_number(self):
        for value, expected in (
            ({"op": "=", "value": 20}, "P2"),
            ({"op": "!=", "value": 20}, "P1 P3 P4"),
            ({"op": ">=", "value": 20}, "P2 P3"),
            ({"op": "<=", "value": "10"}, "P1 P4"),
            ({"op": "between", "value": 6, "value2": 20}, "P1 P2"),
            ({"op": "between", "value": None, "value2": 9}, "P4"),
            ({"op": "=", "value": None}, "P1 P2 P3 P4"),
        ):
            with self.subTest(value=value):
                self.assertEqual(self.names("number", "partner_latitude", value), expected)

    def test_text(self):
        for path, value, expected in (
            ("name", {"op": "in", "values": ["P1", "P3"]}, "P1 P3"),
            ("name", {"op": "not_in", "values": ["P1"]}, "P2 P3 P4"),
            ("name", {"op": "contains", "text": "p2"}, "P2"),
            ("name", {"op": "starts", "text": "%"}, ""),
            ("name", {"op": "starts", "text": "p"}, "P1 P2 P3 P4"),
            ("country_id", {"op": "in", "values": ["Singapore"]}, "P3"),
            ("country_id", {"op": "not_in", "values": ["Singapore"]}, "P1 P2 P4"),
            ("country_id", {"op": "contains", "text": "indo"}, "P1 P2"),
            ("country_id", {"op": "in", "values": ["Nowhere"]}, ""),
            ("country_id.code", {"op": "in", "values": ["SG"]}, "P3"),
            ("category_id", {"op": "in", "values": ["BI Blue"]}, "P1"),
            ("category_id", {"op": "starts", "text": "bi r"}, "P1 P2"),
            ("type", {"op": "in", "values": [self.type_label("invoice")]}, "P2"),
            ("type", {"op": "not_in", "values": [self.type_label("invoice")]}, "P1 P3 P4"),
            ("is_company", {"op": "in", "values": ["No"]}, "P1 P2 P3 P4"),
            ("is_company", {"op": "in", "values": ["Yes"]}, ""),
            ("is_company", {"op": "not_in", "values": ["Yes"]}, "P1 P2 P3 P4"),
            ("name", {"op": "in", "values": []}, "P1 P2 P3 P4"),
        ):
            with self.subTest(path=path, value=value):
                self.assertEqual(self.names("text", path, value), expected)

    def type_label(self, key):
        return dict(self.env["res.partner"]._fields["type"]._description_selection(self.env))[key]

    def test_each_widget_has_its_own_field(self):
        by_date, by_create = self.make(), self.make()
        free = self.make()
        dashboard = self.dashboard(by_date, by_create, free)
        lines = dashboard.line_ids
        filter_id = dashboard.save_filter(False, {"name": "Date", "filter_type": "date", "maps": {
            str(lines[0].id): "x_date", str(lines[1].id): "create_date"}})
        values = {str(filter_id): {"from": "2026-01-01", "to": "2026-01-31"}}
        self.assertEqual([line.get_data(values)["grand_total"] for line in lines], [2, 0, 4])
        info = dashboard.get_dashboard()["filters"]
        self.assertEqual(info[0]["maps"], {lines[0].id: "x_date", lines[1].id: "create_date"})

    def test_filters_are_combined(self):
        dashboard = self.dashboard(self.make())
        line = dashboard.line_ids
        first = dashboard.save_filter(False, {"name": "A", "filter_type": "number", "maps": {str(line.id): "partner_latitude"}})
        second = dashboard.save_filter(False, {"name": "B", "filter_type": "text", "maps": {str(line.id): "country_id"}})
        data = line.get_data({str(first): {"op": ">=", "value": 15}, str(second): {"op": "in", "values": ["Indonesia"]}})
        self.assertEqual(data["grand_total"], 1)
        # opening the records behind the widget shows the same ones
        self.assertEqual(self.env["res.partner"].search(data["domain"]).name, "P2")

    @freeze_time("2026-04-20")
    def test_date_filter_replaces_the_period_of_a_number(self):
        widget = self.make(chart_type="kpi", period="month", date_id=self.field("x_date"))
        dashboard = self.dashboard(widget)
        line = dashboard.line_ids
        self.assertEqual(line.get_data()["value"], 1)
        filter_id = str(dashboard.save_filter(False, {"name": "D", "filter_type": "date", "maps": {str(line.id): "x_date"}}))
        data = line.get_data({filter_id: {"from": "2026-01-15", "to": "2026-01-24"}})
        self.assertEqual((data["value"], data["previous"]["value"], data["period"]), (1, 1, "custom"))
        data = line.get_data({filter_id: {"preset": "last_quarter"}})
        self.assertEqual((data["value"], data["previous"]["value"]), (2, 0))
        # nothing to compare an open range with
        data = line.get_data({filter_id: {"from": "2026-01-01"}})
        self.assertEqual((data["value"], data["previous"]), (3, False))

    @freeze_time("2026-04-10")
    def test_running_period_is_compared_with_the_same_days(self):
        self.partners[2].x_date = date(2026, 3, 25)
        self.partners[0].x_date, self.partners[1].x_date = date(2026, 3, 9), date(2026, 4, 2)
        widget = self.make(chart_type="kpi", period="month", date_id=self.field("x_date"))
        dashboard = self.dashboard(widget)
        filter_id = dashboard.save_filter(False, {
            "name": "D", "filter_type": "date", "maps": {str(dashboard.line_ids.id): "x_date"}})
        data = dashboard.line_ids.get_data({str(filter_id): {"preset": "this_month"}})
        self.assertEqual((data["value"], data["previous"]["value"]), (1, 1))

    def test_calendar_and_filters(self):
        dashboard = self.dashboard(self.make(chart_type="calendar", date_id=self.field("x_date")))
        line = dashboard.line_ids
        filter_id = dashboard.save_filter(False, {"name": "N", "filter_type": "text", "maps": {str(line.id): "name"}})
        events = line.get_events("2026-01-01", "2026-02-01", {str(filter_id): {"op": "in", "values": ["P2"]}})["events"]
        self.assertEqual([event["title"] for event in events], ["P2"])

    def test_wrong_values_and_fields(self):
        dashboard = self.dashboard(self.make())
        line = dashboard.line_ids
        for filter_type, path in (("date", "name"), ("number", "x_date"), ("text", "partner_latitude"),
                                  ("text", "nothing"), ("text", "country_id.nothing"), ("text", "name.code")):
            with self.subTest(path=path), self.assertRaises(UserError):
                dashboard.save_filter(False, {"name": "F", "filter_type": filter_type, "maps": {str(line.id): path}})
        filter_id = str(dashboard.save_filter(False, {"name": "F", "filter_type": "text", "maps": {str(line.id): "name"}}))
        for value in ({"op": "drop", "text": "x"}, "text", {"text": "x"}, ["a"]):
            with self.subTest(value=value):
                self.assertEqual(list(line.get_data({filter_id: value})), ["error"])
        for value in ({"preset": "whenever"}, {"from": "tomorrow"}):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                dashboard.save_filter(False, {"name": "F", "filter_type": "date", "default_value": value})

    def test_edit_and_remove(self):
        dashboard = self.dashboard(self.make(self.user_a), self.make(self.user_a), user=self.user_a)
        first, second = dashboard.line_ids
        filter_id = dashboard.save_filter(False, {
            "name": "F", "filter_type": "text", "default_value": {"op": "in", "values": ["P1"]},
            "maps": {str(first.id): "name", str(second.id): "name"}})
        dashboard.save_filter(filter_id, {
            "name": "G", "filter_type": "date", "default_value": False, "maps": {str(first.id): "x_date"}})
        info = dashboard.get_dashboard()["filters"]
        self.assertEqual(info, [
            {"id": filter_id, "name": "G", "type": "date", "default": None, "maps": {first.id: "x_date"}}])
        dashboard.remove_filter(filter_id)
        self.assertFalse(dashboard.get_dashboard()["filters"])

    def test_hidden_widgets_keep_their_field(self):
        shared, private = self.make(self.user_a, access_type="all"), self.make(self.user_a)
        dashboard = self.dashboard(shared, private, user=self.user_a)
        first, second = dashboard.line_ids
        filter_id = dashboard.save_filter(False, {
            "name": "F", "filter_type": "text", "maps": {str(first.id): "name", str(second.id): "name"}})
        other = dashboard.with_user(self.user_b)
        other.invalidate_recordset()
        self.assertEqual(other.get_dashboard()["filters"][0]["maps"], {first.id: "name"})
        other.save_filter(filter_id, {"name": "F2", "filter_type": "text", "maps": {str(first.id): "city"}})
        dashboard.invalidate_recordset()
        self.assertEqual(dashboard.get_dashboard()["filters"][0]["maps"], {first.id: "city", second.id: "name"})
        # a field of the wrong type is of no use to anybody
        other.save_filter(filter_id, {"name": "F2", "filter_type": "date", "maps": {str(first.id): "x_date"}})
        dashboard.invalidate_recordset()
        self.assertEqual(dashboard.get_dashboard()["filters"][0]["maps"], {first.id: "x_date"})
        with self.assertRaises(AccessError):
            second.with_user(self.user_b).get_data()

    def test_options(self):
        dashboard = self.dashboard(self.make())
        line = str(dashboard.line_ids.id)
        self.assertEqual(dashboard.get_filter_options({line: "country_id"}), ["Indonesia", "Singapore"])
        self.assertEqual(dashboard.get_filter_options({line: "country_id"}, "sing"), ["Singapore"])
        self.assertEqual(dashboard.get_filter_options({line: "name"}), ["P1", "P2", "P3", "P4"])
        self.assertEqual(dashboard.get_filter_options({line: "is_company"}), ["No", "Yes"])
        self.assertIn(self.type_label("invoice"), dashboard.get_filter_options({line: "type"}))
        self.assertEqual(dashboard.get_filter_options({line: "country_id.code"}, "SG"), ["SG"])
        self.assertEqual(dashboard.get_filter_options({line: "nothing"}), [])

    def test_fields_the_viewer_cannot_read(self):
        """A filter must not tell anything about a field that is hidden from the viewer."""
        dashboard = self.dashboard(self.make(access_type="all"))
        line = dashboard.line_ids
        maps = {str(line.id): "city"}
        filter_id = dashboard.save_filter(False, {"name": "C", "filter_type": "text", "maps": maps})
        values = {str(filter_id): {"op": "contains", "text": "a"}}
        other = line.with_user(self.user_b)
        self.assertNotIn("error", other.get_data(values))
        self.patch(self.env["res.partner"]._fields["city"], "groups", "base.group_system")
        for env in self.env.transaction.envs:
            env._field_access_memo.clear()  # remembered from the call above
        self.assertEqual(list(other.get_data(values)), ["error"])
        self.assertEqual(other.dashboard_id.get_filter_options(maps), [])
        with self.assertRaises(UserError):
            other.dashboard_id.save_filter(False, {"name": "C", "filter_type": "text", "maps": maps})

    def test_password_is_not_a_filter(self):
        widget = self.make(model_id=self.env["ir.model"]._get("res.users").id, domain="[]",
                           groupby_id=self.env["ir.model.fields"]._get("res.users", "active").id)
        dashboard = self.dashboard(widget)
        with self.assertRaises(UserError):
            dashboard.save_filter(False, {
                "name": "P", "filter_type": "text", "maps": {str(dashboard.line_ids.id): "password"}})

    def test_copy_dashboard(self):
        dashboard = self.dashboard(self.make(), self.make())
        first, second = dashboard.line_ids
        dashboard.save_filter(False, {"name": "F", "filter_type": "text", "maps": {str(second.id): "name"}})
        new = dashboard.copy()
        self.assertEqual(new.filter_ids.map_ids.line_id, new.line_ids[1])
        self.assertEqual(new.filter_ids.map_ids.field_path, "name")
        self.assertEqual(dashboard.filter_ids.map_ids.line_id, second)

    def test_new_data_source_removes_the_field(self):
        widget = self.make()
        dashboard = self.dashboard(widget)
        dashboard.save_filter(False, {"name": "F", "filter_type": "text", "maps": {str(dashboard.line_ids.id): "name"}})
        widget.write({"model_id": self.env["ir.model"]._get("res.country").id, "domain": "[]",
                      "groupby_id": self.env["ir.model.fields"]._get("res.country", "currency_id").id})
        self.assertFalse(dashboard.filter_ids.map_ids)
        self.assertNotIn("error", dashboard.line_ids.get_data())
