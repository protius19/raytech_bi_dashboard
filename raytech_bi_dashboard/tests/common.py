from odoo.tests import TransactionCase, new_test_user


class BiCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.tz = "Asia/Jakarta"
        cls.user_a = new_test_user(cls.env, "bi_a", groups="raytech_bi_dashboard.group_bi_user,base.group_partner_manager")
        cls.user_b = new_test_user(cls.env, "bi_b", groups="raytech_bi_dashboard.group_bi_user")
        cls.admin = new_test_user(cls.env, "bi_admin", groups="raytech_bi_dashboard.group_bi_admin")
        cls.outsider = new_test_user(cls.env, "bi_none", groups="base.group_user")

        cls.model = cls.env["ir.model"]._get("res.partner")
        cls.tags = cls.env["res.partner.category"].create([{"name": "BI Red"}, {"name": "BI Blue"}])
        cls.country_id = cls.env.ref("base.id")
        cls.country_sg = cls.env.ref("base.sg")
        cls.env["ir.model.fields"].create({
            "name": "x_date", "field_description": "Test Date", "model_id": cls.model.id, "ttype": "date"})
        P = cls.env["res.partner"]
        # color is the only stored number on a partner without other modules; ref marks our records
        cls.partners = P.create([
            {"name": "P1", "ref": "bi-test", "country_id": cls.country_id.id, "type": "contact", "x_date": "2026-01-10",
             "partner_latitude": 10, "category_id": [(6, 0, cls.tags.ids)]},
            {"name": "P2", "ref": "bi-test", "country_id": cls.country_id.id, "type": "invoice", "x_date": "2026-01-20",
             "partner_latitude": 20, "category_id": [(6, 0, cls.tags[:1].ids)]},
            {"name": "P3", "ref": "bi-test", "country_id": cls.country_sg.id, "type": "contact", "x_date": "2026-04-05",
             "partner_latitude": 40},
            {"name": "P4", "ref": "bi-test", "type": "contact", "partner_latitude": 5},
        ])

    @classmethod
    def field(cls, name):
        return cls.env["ir.model.fields"]._get("res.partner", name).id

    def widget_vals(self, **vals):
        return {
            "name": "Test", "model_id": self.model.id, "domain": "[('ref', '=', 'bi-test')]",
            "groupby_id": self.field("country_id"), **vals,
        }

    def make(self, user=None, **vals):
        env = self.env(user=user) if user else self.env
        return env["raytech.bi.widget"].create(self.widget_vals(**vals))

    def lat(self, aggregator="sum"):
        return {"aggregator": aggregator, "measure_id": self.field("partner_latitude")}
