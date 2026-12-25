/** @odoo-module **/

import {
    Component,
    onMounted,
    onWillStart,
    onWillUnmount,
    onWillUpdateProps,
    proxy,
    signal,
    t,
    useProps,
} from "@odoo/owl";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { browser } from "@web/core/browser/browser";
import { download } from "@web/core/network/download";
import { registry } from "@web/core/registry";
import { KeepLast } from "@web/core/utils/concurrency";
import { useService } from "@web/core/utils/hooks";
import { useSortable } from "@web/core/utils/sortable_owl";
import { Layout } from "@web/search/layout";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";
import { SelectCreateDialog } from "@web/views/view_dialogs/select_create_dialog";
import { BiFilterPill } from "../filter/filter_bar";
import { BiFilterDialog } from "../filter/filter_dialog";
import { hasValue } from "../filter/filter_value";
import { BiPopover } from "../filter/popover";
import { BiWidgetView } from "../widget_view/widget_view";

const WIDTHS = [
    ["3", _t("One quarter")],
    ["4", _t("One third")],
    ["6", _t("Half")],
    ["8", _t("Two thirds")],
    ["12", _t("Full width")],
];
const HEIGHTS = [
    ["tiny", _t("Very low")],
    ["small", _t("Low")],
    ["medium", _t("Medium")],
    ["large", _t("High")],
];

const CANVAS_TYPES = ["bar", "line", "area", "combo", "donut", "pie", "polar", "radar", "scatter", "bubble", "gauge"];
const TICK = 5000;

/** One widget on a dashboard. Loads its own data, so a slow widget does not hold up the others. */
export class BiWidgetCard extends Component {
    static template = "raytech_bi_dashboard.WidgetCard";
    static components = { BiPopover, BiWidgetView };
    props = useProps({
        line: t.object(),
        editing: t.boolean(),
        refreshKey: t.number(),
        // {filter id: value} of the filters that apply to this widget
        filters: t.object(),
        canExport: t.boolean(),
        onChange: t.function(),
        onRemove: t.function(),
    });

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.keepLast = new KeepLast();
        this.state = proxy({ data: null, loading: false, showTable: false });
        this.widths = WIDTHS;
        this.heights = HEIGHTS;
        // Not awaited: the dashboard appears first, the numbers follow.
        onWillStart(() => {
            this.load(this.props.filters);
        });
        onWillUpdateProps((nextProps) => {
            const filtersChanged = JSON.stringify(nextProps.filters) !== JSON.stringify(this.props.filters);
            if (filtersChanged || nextProps.refreshKey !== this.props.refreshKey) {
                this.load(nextProps.filters);
            }
        });
        this.viewApi = {};
    }

    get canToggle() {
        const { data } = this.state;
        return Boolean(data?.rows) && !["pivot", "heatmap"].includes(data.chart_type);
    }

    get subtitle() {
        const { data } = this.state;
        return data ? [...(data.measures || []).map((measure) => measure.label), data.row_label].filter(Boolean).join(" · ") : "";
    }

    get canExportData() {
        const { data } = this.state;
        return this.props.canExport && data && !data.error && !["text", "calendar"].includes(data.chart_type);
    }

    get canExportImage() {
        const { data, showTable } = this.state;
        return data && !data.error && !showTable && CANVAS_TYPES.includes(data.chart_type);
    }

    async exportData(format, close) {
        close();
        await download({
            url: "/raytech_bi_dashboard/export",
            data: {
                data: JSON.stringify({ line_id: this.props.line.id, format, filters: this.props.filters }),
            },
        });
    }

    exportImage(close) {
        close();
        const image = this.viewApi.getImage?.(this.props.line.name, this.subtitle);
        if (image) {
            const link = document.createElement("a");
            link.href = image;
            link.download = `${this.props.line.name}.png`;
            link.click();
        }
    }

    fetchEvents(dateFrom, dateTo) {
        return this.orm.silent.call("raytech.bi.dashboard.line", "get_events", [
            [this.props.line.id],
            dateFrom,
            dateTo,
            this.props.filters,
        ]);
    }

    async load(filters) {
        this.state.loading = true;
        try {
            this.state.data = await this.keepLast.add(
                this.orm.silent.call("raytech.bi.dashboard.line", "get_data", [[this.props.line.id], filters])
            );
        } catch (error) {
            this.state.data = { error: _t("This widget could not be loaded.") };
            throw error;
        } finally {
            this.state.loading = false;
        }
    }

    toggleTable() {
        this.state.showTable = !this.state.showTable;
    }

    openWidget() {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "raytech.bi.widget",
            res_id: this.props.line.widget_id,
            views: [[false, "form"]],
        });
    }
}

export class BiDashboard extends Component {
    static template = "raytech_bi_dashboard.Dashboard";
    static components = { Layout, BiFilterPill, BiWidgetCard };
    props = useProps(standardActionServiceProps);

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.dialog = useService("dialog");
        this.gridRef = signal.ref();
        this.state = proxy({
            dashboard: null,
            editing: false,
            refreshKey: 0,
            filters: {},
            updatedAt: "",
            printing: false,
        });

        const { params, context } = this.props.action;
        // A menu item carries the dashboard in its params, the "Open" button in the context.
        this.dashboardId = params?.dashboard_id || Number(context?.active_id) || false;

        onWillStart(async () => {
            await this.load();
            this.restoreFilters();
            this.markUpdated();
        });
        onMounted(() => {
            this.timer = browser.setInterval(() => this.refreshWhenDue(), TICK);
        });
        onWillUnmount(() => browser.clearInterval(this.timer));

        useSortable({
            enable: () => this.state.editing,
            ref: this.gridRef,
            elements: ".o_bi_card",
            handle: ".o_bi_handle",
            cursor: "grabbing",
            onDrop: ({ element, previous }) => this.moveLine(element, previous),
        });
    }

    async load() {
        if (!this.dashboardId) {
            return;
        }
        this.state.dashboard = await this.orm.call("raytech.bi.dashboard", "get_dashboard", [[this.dashboardId]]);
        this.env.config.setDisplayName(this.state.dashboard.name);
    }

    get lines() {
        return this.state.dashboard ? this.state.dashboard.lines : [];
    }

    async saveLines(commands) {
        await this.orm.write("raytech.bi.dashboard", [this.dashboardId], { line_ids: commands });
    }

    async refresh() {
        await this.load();
        this.reloadWidgets();
    }

    reloadWidgets() {
        this.state.refreshKey++;
        this.markUpdated();
    }

    markUpdated() {
        this.lastUpdate = Date.now();
        this.state.updatedAt = luxon.DateTime.local().toLocaleString(luxon.DateTime.TIME_SIMPLE);
    }

    /** Automatic refresh. Waits while nobody is looking or while the layout is being changed. */
    refreshWhenDue() {
        const minutes = this.state.dashboard?.refresh_interval;
        if (minutes && !document.hidden && !this.state.editing && Date.now() - this.lastUpdate >= minutes * 60000) {
            this.reloadWidgets();
        }
    }

    /** Lets the browser print the dashboard, or save it as PDF. */
    async print() {
        this.state.printing = true; // sets the width of the paper
        const page = document.createElement("style");
        page.textContent = "@page { size: landscape; margin: 10mm; }";
        document.head.append(page);
        await new Promise((resolve) => browser.setTimeout(resolve, 600)); // the charts follow
        window.print(); // returns when the user closes the print window
        page.remove();
        this.state.printing = false;
    }

    // ---------------------------------------------------------------------
    // Filters
    // ---------------------------------------------------------------------

    get filters() {
        return this.state.dashboard ? this.state.dashboard.filters : [];
    }

    get storageKey() {
        return `raytech_bi_dashboard.filters.${this.state.dashboard.user_id}.${this.dashboardId}`;
    }

    /** Values chosen earlier in this tab, so that coming back from a list of records keeps them. */
    restoreFilters() {
        let stored = {};
        try {
            stored = JSON.parse(browser.sessionStorage.getItem(this.storageKey)) || {};
        } catch {
            // not readable: use the defaults
        }
        for (const filter of this.filters) {
            this.state.filters[filter.id] = filter.id in stored ? stored[filter.id] : filter.default;
        }
    }

    setFilter(filter, value) {
        this.state.filters[filter.id] = value;
        browser.sessionStorage.setItem(this.storageKey, JSON.stringify(this.state.filters));
    }

    get canResetFilters() {
        return this.filters.some(
            (filter) => JSON.stringify(this.state.filters[filter.id] || null) !== JSON.stringify(filter.default || null)
        );
    }

    resetFilters() {
        for (const filter of this.filters) {
            this.setFilter(filter, filter.default);
        }
    }

    getLineFilters(line) {
        const values = {};
        for (const filter of this.filters) {
            const value = this.state.filters[filter.id];
            if (line.id in filter.maps && hasValue(filter.type, value)) {
                values[filter.id] = value;
            }
        }
        return values;
    }

    loadOptions(maps, search) {
        return this.orm.silent.call("raytech.bi.dashboard", "get_filter_options", [[this.dashboardId], maps, search]);
    }

    editFilter(filter) {
        this.dialog.add(BiFilterDialog, {
            filter: filter || null,
            lines: this.lines,
            loadOptions: (maps, search) => this.loadOptions(maps, search),
            onSave: async (vals) => {
                const id = await this.orm.call("raytech.bi.dashboard", "save_filter", [
                    [this.dashboardId],
                    filter ? filter.id : false,
                    vals,
                ]);
                await this.load();
                this.setFilter({ id }, vals.default_value || null);
                this.state.refreshKey++;
            },
            onRemove: async () => {
                await this.orm.call("raytech.bi.dashboard", "remove_filter", [[this.dashboardId], filter.id]);
                await this.load();
            },
        });
    }

    toggleEditing() {
        this.state.editing = !this.state.editing;
    }

    async moveLine(element, previous) {
        const lines = [...this.lines];
        const id = Number(element.dataset.id);
        const [line] = lines.splice(lines.findIndex((item) => item.id === id), 1);
        const position = previous ? lines.findIndex((item) => item.id === Number(previous.dataset.id)) + 1 : 0;
        lines.splice(position, 0, line);
        this.state.dashboard.lines = lines;
        await this.saveLines(lines.map((item, index) => [1, item.id, { sequence: index + 1 }]));
    }

    async changeLine(line, values) {
        Object.assign(line, values);
        await this.saveLines([[1, line.id, values]]);
    }

    removeLine(line) {
        this.dialog.add(ConfirmationDialog, {
            title: _t("Remove from dashboard"),
            body: _t("%s is taken off this dashboard. The widget itself is kept.", line.name),
            confirmLabel: _t("Remove"),
            confirm: async () => {
                await this.saveLines([[2, line.id]]);
                await this.load();
            },
            cancel: () => {},
        });
    }

    addWidgets() {
        this.dialog.add(SelectCreateDialog, {
            title: _t("Add Widgets"),
            resModel: "raytech.bi.widget",
            domain: [["id", "not in", this.lines.map((line) => line.widget_id)]],
            context: {},
            onSelected: async (widgetIds) => {
                const last = this.lines.length;
                await this.saveLines(
                    widgetIds.map((widgetId, index) => [0, 0, { widget_id: widgetId, sequence: last + index + 1 }])
                );
                await this.load();
            },
        });
    }

    /** Downloads the design of the dashboard, without data. */
    async exportDesign() {
        this.action.doAction(await this.orm.call("raytech.bi.dashboard", "action_export", [[this.dashboardId]]));
    }

    openSettings() {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "raytech.bi.dashboard",
            res_id: this.dashboardId,
            views: [[false, "form"]],
        });
    }
}

registry.category("actions").add("raytech_bi_dashboard.dashboard", BiDashboard);
