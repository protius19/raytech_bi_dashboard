import json
from datetime import date

from odoo import http
from odoo.exceptions import AccessError
from odoo.tests import HttpCase, tagged

from .common import BiCommon


@tagged("post_install", "-at_install")
class TestExport(BiCommon, HttpCase):

    def line(self, **vals):
        widget = self.make(**vals)
        return self.env["raytech.bi.dashboard"].create({
            "name": "D", "line_ids": [(0, 0, {"widget_id": widget.id})]}).line_ids

    def allow(self, user):
        self.env.ref("base.group_allow_export").write({"user_ids": [(4, user.id)]})

    def test_tables(self):
        _name, header, rows = self.line(chart_type="combo", aggregator2="sum",
                                        measure2_id=self.field("partner_latitude"))._get_export()
        self.assertEqual(len(header), 3)
        self.assertEqual(sorted(rows), [["Indonesia", 2, 30], ["None", 1, 5], ["Singapore", 1, 40]])
        _name, header, rows = self.line(chart_type="pivot", column_id=self.field("type"))._get_export()
        self.assertEqual(header[-1], "Total")
        self.assertEqual({row[0]: row[-1] for row in rows}, {"Indonesia": 2, "None": 1, "Singapore": 1})
        _name, header, rows = self.line(chart_type="gauge", target_value=8)._get_export()
        self.assertEqual(rows, [[4, 8]])

    def test_list_exports_every_record(self):
        fields = [(0, 0, {"field_id": self.field(name), "sequence": index})
                  for index, name in enumerate(["name", "country_id", "x_date", "is_company", "partner_latitude"])]
        line = self.line(chart_type="list", row_limit=1, order_id=self.field("name"), order_desc=False, field_ids=fields)
        _name, _header, rows = line._get_export()
        self.assertEqual(rows[0], ["P1", "Indonesia", date(2026, 1, 10), "No", 10.0])
        self.assertEqual(rows[3], ["P4", None, None, "No", 5.0])

    def test_only_with_the_export_right(self):
        line = self.line(access_type="all").with_user(self.user_b)
        self.assertFalse(line.dashboard_id.get_dashboard()["can_export"])
        with self.assertRaises(AccessError):
            line._get_export()
        self.allow(self.user_b)
        self.assertTrue(line.dashboard_id.get_dashboard()["can_export"])
        line._get_export()
        private = self.line().with_user(self.user_b)
        with self.assertRaises(AccessError):
            private._get_export()

    def test_download(self):
        self.partners[0].name = "=1+1"
        line = self.line(access_type="all", chart_type="list",
                         field_ids=[(0, 0, {"field_id": self.field("name")})])
        filter_id = line.dashboard_id.save_filter(False, {
            "name": "F", "filter_type": "number", "maps": {str(line.id): "partner_latitude"}})
        self.allow(self.user_b)
        self.user_b.password = "bi_b_password"
        self.authenticate("bi_b", "bi_b_password")
        params = {"line_id": line.id, "filters": {str(filter_id): {"op": "<=", "value": 20}}}

        def fetch(file_format):
            return self.url_open("/raytech_bi_dashboard/export", data={
                "data": json.dumps({**params, "format": file_format}), "csrf_token": self.csrf()})

        response = fetch("csv")
        self.assertEqual(response.status_code, 200)
        lines = response.content.decode("utf-8-sig").split()
        self.assertEqual(sorted(lines), ["'=1+1", "Name", "P2", "P4"])
        response = fetch("xlsx")
        self.assertEqual(response.content[:2], b"PK")
        self.assertIn(".xlsx", response.headers["Content-Disposition"])

    def csrf(self):
        return http.Request.csrf_token(self)
