import csv
import datetime
import io
import json
import logging

import xlsxwriter
from werkzeug.exceptions import BadRequest, InternalServerError

from odoo import http
from odoo.http import request
from odoo.http.dispatcher import serialize_exception
from odoo.http.stream import content_disposition

_logger = logging.getLogger(__name__)

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class BiExport(http.Controller):

    @http.route("/raytech_bi_dashboard/export", type="http", auth="user", methods=["POST"])
    def export(self, data, **_kwargs):
        """Download the data of one widget on a dashboard, with the filters the viewer chose."""
        try:
            params = json.loads(data)
            line = request.env["raytech.bi.dashboard.line"].browse(int(params["line_id"]))
            name, header, rows = line._get_export(params.get("filters"))
            if params.get("format") == "csv":
                content, mimetype, extension = self._to_csv(header, rows), "text/csv;charset=utf-8", "csv"
            else:
                content, mimetype, extension = self._to_xlsx(header, rows), XLSX, "xlsx"
        except Exception as error:
            _logger.info("BI export failed", exc_info=True)
            # The format the web client shows as an error message
            payload = json.dumps({
                "code": 200, "message": "Odoo Server Error", "data": serialize_exception(error)})
            raise InternalServerError(payload) from error
        return request.make_response(content, headers=[
            ("Content-Type", mimetype),
            ("Content-Disposition", content_disposition(f"{name}.{extension}")),
        ])

    @http.route("/raytech_bi_dashboard/dashboard/export", type="http", auth="user", methods=["GET"])
    def export_dashboards(self, ids, **_kwargs):
        """Download the design of dashboards, to import it in another database."""
        try:
            dashboards = request.env["raytech.bi.dashboard"].browse([int(item) for item in ids.split(",")])
        except ValueError as error:
            raise BadRequest() from error
        content = json.dumps(dashboards._export_design(), ensure_ascii=False, indent=2)
        name = dashboards.name if len(dashboards) == 1 else "Dashboards"
        return request.make_response(content.encode(), headers=[
            ("Content-Type", "application/json;charset=utf-8"),
            ("Content-Disposition", content_disposition(f"{name}.json")),
        ])

    def _to_csv(self, header, rows):
        def clean(value):
            # Spreadsheet programs run a text that starts like this as a formula
            if isinstance(value, str) and value.startswith(("=", "-", "+", "@")):
                return "'" + value
            return "" if value is None else value

        output = io.StringIO()
        writer = csv.writer(output, quoting=csv.QUOTE_MINIMAL)
        writer.writerows([clean(value) for value in row] for row in [header, *rows])
        return output.getvalue().encode("utf-8-sig")  # the mark tells Excel which encoding it is

    def _to_xlsx(self, header, rows):
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {"in_memory": True})
        sheet = workbook.add_worksheet()
        bold = workbook.add_format({"bold": True, "bottom": 1})
        formats = {
            datetime.datetime: workbook.add_format({"num_format": "yyyy-mm-dd hh:mm:ss"}),
            datetime.date: workbook.add_format({"num_format": "yyyy-mm-dd"}),
            float: workbook.add_format({"num_format": "#,##0.00"}),
        }
        for column, label in enumerate(header):
            sheet.write_string(0, column, str(label), bold)
            texts = [str(row[column]) for row in rows[:200] if column < len(row) and row[column] is not None]
            sheet.set_column(column, column, min(max(map(len, [str(label), *texts])) + 2, 50))
        for index, row in enumerate(rows, 1):
            for column, value in enumerate(row):
                if value is None:
                    continue
                if isinstance(value, (datetime.date, datetime.datetime)):
                    sheet.write_datetime(index, column, value, formats[type(value)])
                elif isinstance(value, (int, float)):
                    sheet.write_number(index, column, value, formats.get(type(value)))
                else:
                    sheet.write_string(index, column, str(value))
        sheet.freeze_panes(1, 0)
        workbook.close()
        return output.getvalue()
