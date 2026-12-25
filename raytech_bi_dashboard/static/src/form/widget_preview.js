/** @odoo-module **/

import { Component, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { KeepLast } from "@web/core/utils/concurrency";
import { useService } from "@web/core/utils/hooks";
import { useDebounced } from "@web/core/utils/timing";
import { useRecordObserver } from "@web/model/relational_model/utils";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";
import { BiWidgetView } from "../widget_view/widget_view";

const PREVIEW_FIELDS = [
    "model_id", "domain", "chart_type", "aggregator", "measure_id", "groupby_id", "groupby_interval",
    "column_id", "column_interval", "sort_by", "row_limit", "stacked", "horizontal",
];

/** Shows the widget as it will look, while its form is being filled in. */
export class BiWidgetPreview extends Component {
    static template = "raytech_bi_dashboard.WidgetPreview";
    static components = { BiWidgetView };
    static props = { ...standardWidgetProps };

    setup() {
        this.orm = useService("orm");
        this.keepLast = new KeepLast();
        this.state = useState({ data: null, hint: "" });
        this.lastValues = null;
        this.loadSoon = useDebounced((values) => this.load(values), 300);
        useRecordObserver((record) => {
            const values = {};
            for (const name of PREVIEW_FIELDS) {
                const value = record.data[name];
                values[name] = Array.isArray(value) ? value[0] : value;
            }
            const serialized = JSON.stringify(values);
            if (serialized === this.lastValues) {
                return;
            }
            this.lastValues = serialized;
            this.state.hint = this.getHint(values);
            if (!this.state.hint) {
                this.loadSoon(values);
            }
        });
    }

    getHint(values) {
        if (!values.model_id) {
            return _t("Choose a data source to see a preview.");
        }
        if (!values.groupby_id) {
            return _t("Choose a field to group by.");
        }
        if (values.aggregator !== "count" && !values.measure_id) {
            return _t("Choose the field to calculate with.");
        }
        return "";
    }

    async load(values) {
        const data = await this.keepLast.add(
            this.orm.silent.call("raytech.bi.widget", "preview_data", [values])
        );
        this.state.data = data;
    }
}

registry.category("view_widgets").add("raytech_bi_preview", { component: BiWidgetPreview });
