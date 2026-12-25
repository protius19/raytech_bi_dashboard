"""Dashboards as files: design once, and use the dashboard in other databases.

Nothing in a file depends on ids of the database it came from. Models and fields are written by name.
Records in the filter of a widget are written with their external id and name, and looked up again on import.
"""
import ast
import base64
import binascii
import json
import logging

import psycopg2

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from .bi_widget import GROUPED_TYPES, MEASURED_TYPES, NUMBER_TYPES, SECOND_MEASURE_TYPES, SPLIT_TYPES

_logger = logging.getLogger(__name__)

FILE_FORMAT = "raytech_bi_dashboard"
FILE_VERSION = 1
MAX_FILE_SIZE = 5 * 1024 * 1024
# Matches no record. Takes the place of a record that is not in this database.
NO_RECORD = -1

# Settings of a widget that mean the same in every database
WIDGET_SETTINGS = (
    "name", "chart_type", "aggregator", "groupby_interval", "column_interval", "sort_by", "row_limit", "stacked",
    "horizontal", "aggregator2", "aggregator3", "second_axis", "period", "higher_is_better", "target_value",
    "order_desc", "access_type")
WIDGET_FIELDS = ("groupby_id", "column_id", "measure_id", "measure2_id", "measure3_id", "date_id", "date_end_id",
                 "order_id")


class BiWidget(models.Model):
    _inherit = "raytech.bi.widget"

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

    def _export_design(self):
        self.ensure_one()
        design = {name: self[name] for name in WIDGET_SETTINGS}
        xmlids = self.sudo().group_ids.get_external_id()
        design["groups"] = [{"xmlid": xmlids[group.id], "name": group.name} for group in self.sudo().group_ids]
        if self.chart_type == "text":
            return {**design, "text_content": self.text_content or ""}
        domain, records = self._export_domain()
        return {
            **design,
            "model": self.model_name,
            "model_label": self.model_id.sudo().name,
            "app": self.env[self.model_name]._original_module if self.model_name in self.env else "",
            "domain": domain,
            "records": records,
            "fields": {name: self[name].sudo().name for name in self._get_used_field_settings() if self[name]},
            "columns": self.field_ids.sorted("sequence").field_id.sudo().mapped("name") if self.chart_type == "list" else [],
        }

    def _get_used_field_settings(self):
        """Names of the settings with a field that the chosen type uses. Others may hold a choice made before."""
        kind = self.chart_type
        used = {
            "groupby_id": kind in GROUPED_TYPES,
            "column_id": kind in SPLIT_TYPES,
            "measure_id": kind in MEASURED_TYPES and self.aggregator != "count",
            "measure2_id": kind in SECOND_MEASURE_TYPES and self.aggregator2 != "count",
            "measure3_id": kind == "bubble" and self.aggregator3 != "count",
            "date_id": kind == "calendar" or (kind in NUMBER_TYPES and self.period),
            "date_end_id": kind == "calendar",
            "order_id": kind == "list",
        }
        return [name for name in WIDGET_FIELDS if used[name]]

    def _export_domain(self):
        """:return: the filter, and a description of the records it mentions by id"""
        domain = self.domain or "[]"
        found = {}
        if self.model_name in self.env:
            self._visit_records(self.env[self.model_name], ast.parse(domain.strip(), mode="eval"),
                                lambda Model, node: found.setdefault(Model._name, set()).add(node.value))
        records = []
        for model_name, ids in found.items():
            Model = self.env[model_name]
            xmlids = Model.browse(ids).get_external_id()
            for record_id in sorted(ids):
                try:
                    # With the rights of the user: a name they cannot read does not belong in their file
                    name = Model.with_context(active_test=False).search([("id", "=", record_id)]).display_name
                except AccessError:
                    name = False
                records.append({"model": model_name, "id": record_id, "xmlid": xmlids.get(record_id) or "",
                                "name": name or ""})
        return domain, records

    @api.model
    def _visit_records(self, Model, node, visit):
        """Call ``visit(model, node)`` for every record id in the source code of a domain."""
        parts = node.elts if isinstance(node, (ast.List, ast.Tuple)) else []
        texts = [part.value if isinstance(part, ast.Constant) else None for part in parts]
        if len(parts) != 3 or not isinstance(texts[0], str) or not isinstance(texts[1], str):
            for child in ast.iter_child_nodes(node):
                self._visit_records(Model, child, visit)
            return
        Target = self._get_path_model(Model, texts[0])
        if Target is None:
            return
        if texts[1] in ("any", "not any"):
            self._visit_records(Target, parts[2], visit)
            return
        for item in parts[2].elts if isinstance(parts[2], (ast.List, ast.Tuple)) else [parts[2]]:
            if isinstance(item, ast.Constant) and type(item.value) is int:
                visit(Target, item)

    @api.model
    def _get_path_model(self, Model, path):
        """:return: the model of the records a condition on this path compares with, or None"""
        for position, name in enumerate(path.split(".")):
            if name == "id":
                return Model if position == path.count(".") else None
            field = Model._fields.get(name)
            if not field or field.type not in ("many2one", "many2many", "one2many"):
                return None
            Model = self.env[field.comodel_name]
        return Model

    # ------------------------------------------------------------------
    # Import
    # ------------------------------------------------------------------

    @api.model
    def _import_design(self, design, problems):
        """Create a widget from a file. Raises a UserError when that is not possible in this database."""
        name = str(design["name"])
        vals = {key: design[key] for key in WIDGET_SETTINGS if key in design}
        groups = self.env["res.groups"]
        for group in design.get("groups") or []:
            record = self._find_xmlid(groups, group.get("xmlid"))
            if not record:
                problems.append(_("Widget %(widget)s: group %(group)s does not exist here, so it was not given access.",
                                  widget=name, group=group.get("name")))
            groups |= record
        vals.update(name=name, user_id=self.env.uid, group_ids=[(6, 0, groups.ids)])
        if design.get("chart_type") == "text":
            return self.create({**vals, "text_content": str(design.get("text_content") or "")})

        model_name = design["model"]
        if model_name not in self.env:
            raise UserError(_("It needs %(model)s (%(name)s). Install the app that adds it (%(app)s) and import again.",
                              model=design.get("model_label") or model_name, name=model_name,
                              app=design.get("app") or _("unknown")))
        chosen = {key: self._find_field(model_name, value)
                  for key, value in (design.get("fields") or {}).items() if key in WIDGET_FIELDS}
        columns = [self._find_field(model_name, column) for column in design.get("columns") or []]
        return self.create({
            **vals,
            **{key: field.id for key, field in chosen.items()},
            "model_id": self.env["ir.model"]._get(model_name).id,
            "domain": self._import_domain(design, problems),
            "field_ids": [(0, 0, {"field_id": field.id, "sequence": index}) for index, field in enumerate(columns)],
        })

    @api.model
    def _find_field(self, model_name, name):
        field = self.env["ir.model.fields"]._get(model_name, str(name))
        if not field:
            raise UserError(_("Field %(field)s does not exist on %(model)s here.", field=name, model=model_name))
        return field

    @api.model
    def _find_xmlid(self, Model, xmlid):
        """:return: the record with an external id if it is of the right model, else an empty recordset"""
        record = self.env.ref(xmlid, raise_if_not_found=False) if xmlid and "." in xmlid else None
        return Model.browse(record.id) if record and record._name == Model._name else Model.browse()

    @api.model
    def _import_domain(self, design, problems):
        """Replace the record ids of the other database in a filter by those of this one."""
        domain = str(design.get("domain") or "[]")
        try:
            tree = ast.parse(domain.strip(), mode="eval")
        except (SyntaxError, ValueError) as error:
            raise UserError(_("Its filter is not valid.")) from error
        described = {(item["model"], item["id"]): item for item in design.get("records") or []}
        changes = []

        def visit(Model, node):
            new_id = self._find_record(Model, described.get((Model._name, node.value)), node.value)
            if not new_id:
                item = described.get((Model._name, node.value), {})
                problems.append(_("Widget %(widget)s: %(record)s from its filter was not found here. "
                                  "Open the widget and choose it again.",
                                  widget=design["name"], record=item.get("name") or f"{Model._name} {node.value}"))
            if new_id != node.value:
                changes.append((node, new_id or NO_RECORD))

        self._visit_records(self.env[design["model"]], tree, visit)
        for node, new_id in changes:
            node.value = new_id
        return ast.unparse(tree) if changes else domain

    @api.model
    def _find_record(self, Model, item, old_id):
        """:return: id in this database of a record described in a file, or None when there is no certain match"""
        if not item:
            return None
        record = self._find_xmlid(Model, item.get("xmlid"))
        if record:
            return record.id
        if not item.get("name"):
            return None
        try:
            ids = set(self.env["raytech.bi.dashboard.filter"]._find_records(Model, "in", {"values": [item["name"]]}))
        except AccessError:
            return None
        if old_id in ids:  # the same database, or a copy of it
            return old_id
        return ids.pop() if len(ids) == 1 else None


class BiDashboard(models.Model):
    _inherit = "raytech.bi.dashboard"

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

    def action_export(self):
        return {
            "type": "ir.actions.act_url",
            "url": "/raytech_bi_dashboard/dashboard/export?ids=" + ",".join(map(str, self.ids)),
            "target": "download",
        }

    def _export_design(self):
        """The dashboards as data for a file, with the widgets the current user may see."""
        self.check_access_rights("read")
        self.check_access_rule("read")
        lines = {dashboard: dashboard._get_visible_lines() for dashboard in self}
        widgets = self.env["raytech.bi.dashboard.line"].union(*lines.values()).widget_id
        numbers = {widget: number for number, widget in enumerate(widgets, 1)}
        return {
            "format": FILE_FORMAT,
            "format_version": FILE_VERSION,
            "widgets": [{"number": number, **widget._export_design()} for widget, number in numbers.items()],
            "dashboards": [{
                "name": dashboard.name,
                "description": dashboard.description or "",
                "refresh_interval": dashboard.refresh_interval,
                "widgets": [{"widget": numbers[line.widget_id], "width": line.width, "height": line.height}
                            for line in lines[dashboard]],
                "filters": [{
                    "name": item.name,
                    "type": item.filter_type,
                    "default": item.default_value or None,
                    "fields": [{"widget": numbers[link.line_id.widget_id], "field": link.field_path}
                               for link in item.map_ids if link.line_id in lines[dashboard]],
                } for item in dashboard.filter_ids],
            } for dashboard in self],
        }

    # ------------------------------------------------------------------
    # Import
    # ------------------------------------------------------------------

    @api.model
    def _import_file(self, content):
        """Create the dashboards of a file.

        What does not fit this database is left out and reported, so that the rest can be used.

        :param bytes content: the file
        :return: (new dashboards, list of problems)
        """
        self.check_access_rights("create")
        invalid = _("This is not a dashboard file. Choose a .json file that was exported from BI Dashboard.")
        if len(content) > MAX_FILE_SIZE:
            raise UserError(_("The file is too large."))
        try:
            data = json.loads(content.decode("utf-8-sig"))
        except (ValueError, RecursionError) as error:
            raise UserError(invalid) from error
        if not isinstance(data, dict) or data.get("format") != FILE_FORMAT or not data.get("dashboards"):
            raise UserError(invalid)
        if data.get("format_version") != FILE_VERSION:
            raise UserError(_("This file was made with a newer version of BI Dashboard. Update the app first."))
        try:
            return self._import_design(data)
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            _logger.info("Dashboard file could not be read", exc_info=True)
            raise UserError(_("This file is damaged and cannot be imported.")) from error

    @api.model
    def _import_design(self, data):
        problems, widgets = [], {}
        for design in data["widgets"]:
            notes = []
            widget = self._try_import(
                lambda design=design, notes=notes: self.env["raytech.bi.widget"]._import_design(design, notes),
                _("Widget %s was left out.", design["name"]), problems)
            if widget:
                widgets[design["number"]] = widget
                problems += notes
        if data["widgets"] and not widgets:
            raise UserError("\n".join([_("None of the widgets in this file can be used here."), *problems]))
        dashboards = self.browse()
        for design in data["dashboards"]:
            dashboard = self.create({
                "name": str(design["name"]),
                "description": str(design.get("description") or ""),
                "refresh_interval": design.get("refresh_interval") or "0",
                "line_ids": [(0, 0, {
                    "widget_id": widgets[line["widget"]].id, "width": line["width"], "height": line["height"],
                    "sequence": index,
                }) for index, line in enumerate(design["widgets"], 1) if line["widget"] in widgets],
            })
            dashboard._import_filters(design.get("filters") or [], widgets, problems)
            dashboards |= dashboard
        return dashboards, problems

    def _import_filters(self, designs, widgets, problems):
        lines = {line.widget_id: line for line in self.line_ids}
        for index, design in enumerate(designs, 1):
            name = str(design["name"])
            item = self._try_import(lambda: self.env["raytech.bi.dashboard.filter"].create({
                "dashboard_id": self.id, "name": name, "sequence": index,
                "filter_type": design["type"], "default_value": design.get("default") or False,
            }), _("Filter %s was left out.", name), problems)
            for link in design.get("fields") or [] if item else []:
                widget = widgets.get(link["widget"])
                if widget:
                    self._try_import(lambda: self.env["raytech.bi.dashboard.filter.map"].create({
                        "filter_id": item.id, "line_id": lines[widget].id, "field_path": str(link["field"]),
                    }), _("Filter %(name)s is not connected to widget %(widget)s.", name=name, widget=widget.name),
                        problems)

    def _try_import(self, create, message, problems):
        """Run one step of an import. When it fails, note why and undo only that step."""
        try:
            with self.env.cr.savepoint():
                return create()
        except UserError as error:
            problems.append(f"{message} {error}")
        except (ValueError, psycopg2.DataError, psycopg2.IntegrityError):
            _logger.info("Part of a dashboard file could not be imported", exc_info=True)
            problems.append(_("%s It has settings that are not valid.", message))
        return None


class BiDashboardImport(models.TransientModel):
    _name = "raytech.bi.dashboard.import"
    _description = "Import BI Dashboards"

    file = fields.Binary(string="File", attachment=False)
    file_name = fields.Char()
    dashboard_ids = fields.Many2many("raytech.bi.dashboard", string="New Dashboards", readonly=True)
    problems = fields.Text(readonly=True)

    def action_import(self):
        self.ensure_one()
        if not self.file:
            raise UserError(_("Choose a file first."))
        try:
            content = base64.b64decode(self.file)
        except binascii.Error as error:
            raise UserError(_("The file could not be read. Choose it again.")) from error
        dashboards, problems = self.env["raytech.bi.dashboard"]._import_file(content)
        if not problems:
            return self._open(dashboards)
        self.write({"file": False, "dashboard_ids": [(6, 0, dashboards.ids)], "problems": "\n".join(problems)})
        return {
            "type": "ir.actions.act_window",
            "name": _("Import Dashboard"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "views": [[False, "form"]],
            "target": "new",
        }

    def action_open(self):
        return self._open(self.dashboard_ids)

    def _open(self, dashboards):
        if len(dashboards) == 1:
            return dashboards.action_open()
        return self.env["ir.actions.actions"]._for_xml_id("raytech_bi_dashboard.action_bi_dashboard")
