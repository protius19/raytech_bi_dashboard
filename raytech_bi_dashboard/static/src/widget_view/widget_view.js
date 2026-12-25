/** @odoo-module **/

import { Component, onWillStart, useEffect, useRef } from "@odoo/owl";
import { loadBundle } from "@web/core/assets";
import { cookie } from "@web/core/browser/cookie";
import { Domain } from "@web/core/domain";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { formatFloat, formatInteger } from "@web/views/fields/formatters";

// Eight colours in an order that stays distinguishable for colour-blind readers.
const THEMES = {
    light: {
        series: ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"],
        other: "#a6a6a6",
        surface: "#ffffff",
        text: "#666666",
        grid: "#e8e8e8",
    },
    dark: {
        series: ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"],
        other: "#7d7d7d",
        surface: "#262a36",
        text: "#b5b5b5",
        grid: "#3c3f4c",
    },
};

function shorten(label, length = 24) {
    return label.length > length ? `${label.slice(0, length - 1)}…` : label;
}

/** Draws the data of one widget: a bar chart, a donut, or a table. */
export class BiWidgetView extends Component {
    static template = "raytech_bi_dashboard.WidgetView";
    static props = {
        data: Object,
        showTable: { type: Boolean, optional: true },
    };

    setup() {
        this.action = useService("action");
        this.canvasRef = useRef("canvas");
        this.theme = THEMES[cookie.get("color_scheme") === "dark" ? "dark" : "light"];
        this.chart = null;
        onWillStart(() => loadBundle("web.chartjs_lib"));
        useEffect(
            () => {
                this.renderChart();
                return () => this.destroyChart();
            },
            () => [this.props.data, this.props.showTable]
        );
    }

    get data() {
        return this.props.data;
    }

    get isTable() {
        return this.data.chart_type === "pivot" || this.props.showTable;
    }

    /** Why a donut cannot be drawn, or false. */
    get donutProblem() {
        if (this.data.error || this.data.chart_type !== "donut" || this.isTable) {
            return false;
        }
        if (this.data.rows.some((row) => row.total < 0)) {
            return _t("Some values are negative, so they cannot be shown as parts of a whole. Use a bar chart instead.");
        }
        return this.donutTotal ? false : _t("All values are zero.");
    }

    get overallLabel() {
        return _t("Total");
    }

    get donutTotal() {
        return this.data.rows.reduce((sum, row) => sum + (row.total || 0), 0);
    }

    get truncatedMessage() {
        const { more_rows, more_columns, rows, columns } = this.data;
        const parts = [];
        if (more_rows) {
            parts.push(_t("Showing %s groups; there are more.", rows.length));
        }
        if (more_columns) {
            parts.push(_t("Showing %s columns; there are more.", columns.length));
        }
        if (parts.length && this.isTable) {
            parts.push(_t("Totals include everything."));
        }
        return parts.join(" ");
    }

    format(value) {
        if (value === null || value === undefined || value === false) {
            return "";
        }
        return this.data.is_integer ? formatInteger(value) : formatFloat(value, { digits: this.data.digits });
    }

    formatTick(value) {
        if (Math.abs(value) >= 10000) {
            // 800k instead of 800.0k
            return formatFloat(value, { humanReadable: true, decimals: 1 }).replace(/[.,]0(?=\D*$)/, "");
        }
        return Number.isInteger(value) ? formatInteger(value) : formatFloat(value, { digits: this.data.digits || [16, 2] });
    }

    percentage(value) {
        return `${formatFloat((100 * (value || 0)) / this.donutTotal, { digits: [16, 1] })}%`;
    }

    color(item, index) {
        return item.other ? this.theme.other : this.theme.series[index % this.theme.series.length];
    }

    // ---------------------------------------------------------------------
    // Chart
    // ---------------------------------------------------------------------

    destroyChart() {
        if (this.chart) {
            this.chart.destroy();
            this.chart = null;
        }
    }

    renderChart() {
        this.destroyChart();
        if (!this.canvasRef.el) {
            return;
        }
        const config = this.data.chart_type === "donut" ? this.donutConfig() : this.barConfig();
        this.chart = new window.Chart(this.canvasRef.el, config);
    }

    baseOptions() {
        return {
            responsive: true,
            maintainAspectRatio: false,
            animation: false,
            onHover: (ev, elements) => {
                ev.native.target.style.cursor = elements.length ? "pointer" : "default";
            },
        };
    }

    barConfig() {
        const { rows, columns, cells, measure_label, horizontal, stacked } = this.data;
        const isStacked = columns.length > 0 && stacked;
        const bar = {
            maxBarThickness: 24,
            borderRadius: isStacked ? 0 : 4,
            borderColor: this.theme.surface,
            borderWidth: isStacked ? 1 : 0,
        };
        const datasets = columns.length
            ? columns.map((column, index) => ({
                  ...bar,
                  label: column.label,
                  data: cells.map((values) => values[index]),
                  backgroundColor: this.color(column, index),
              }))
            : [{ ...bar, label: measure_label, data: rows.map((row) => row.total), backgroundColor: this.theme.series[0] }];
        const ticks = { color: this.theme.text };
        const categoryAxis = {
            stacked: isStacked,
            grid: { display: false },
            border: { color: this.theme.grid },
            ticks: {
                ...ticks,
                autoSkip: !horizontal || rows.length > 40,
                callback: (value, index) => shorten(rows[index]?.label ?? ""),
            },
        };
        const valueAxis = {
            stacked: isStacked,
            beginAtZero: true,
            grid: { color: this.theme.grid },
            border: { display: false },
            ticks: { ...ticks, maxTicksLimit: 6, callback: (value) => this.formatTick(value) },
        };
        return {
            type: "bar",
            data: { labels: rows.map((row) => row.label), datasets },
            options: {
                ...this.baseOptions(),
                indexAxis: horizontal ? "y" : "x",
                interaction: { mode: "nearest", axis: horizontal ? "y" : "x", intersect: false },
                scales: horizontal ? { x: valueAxis, y: categoryAxis } : { x: categoryAxis, y: valueAxis },
                plugins: {
                    legend: {
                        display: columns.length > 0,
                        position: "top",
                        align: "start",
                        labels: {
                            color: this.theme.text,
                            boxWidth: 10,
                            boxHeight: 10,
                            generateLabels: (chart) =>
                                window.Chart.defaults.plugins.legend.labels
                                    .generateLabels(chart)
                                    .map((item) => ({ ...item, text: shorten(item.text), lineWidth: 0 })),
                        },
                    },
                    tooltip: {
                        mode: "index",
                        filter: (item) => item.raw !== null,
                        callbacks: {
                            label: (item) => ` ${item.dataset.label}: ${this.format(item.raw)}`,
                            footer: (items) =>
                                items.length > 1 && rows[items[0].dataIndex].total !== null
                                    ? `${_t("Total")}: ${this.format(rows[items[0].dataIndex].total)}`
                                    : "",
                        },
                    },
                },
                onClick: (ev, elements, chart) => {
                    const [element] = chart.getElementsAtEventForMode(ev, "nearest", { intersect: true }, false);
                    if (element) {
                        this.openRecords(rows[element.index], columns[element.datasetIndex]);
                    }
                },
            },
        };
    }

    donutConfig() {
        const { rows } = this.data;
        return {
            type: "doughnut",
            data: {
                labels: rows.map((row) => row.label),
                datasets: [
                    {
                        data: rows.map((row) => row.total),
                        backgroundColor: rows.map((row, index) => this.color(row, index)),
                        borderColor: this.theme.surface,
                        borderWidth: rows.length > 1 ? 2 : 0,
                    },
                ],
            },
            options: {
                ...this.baseOptions(),
                cutout: "62%",
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            label: (item) => ` ${this.format(item.raw)} (${this.percentage(item.raw)})`,
                        },
                    },
                },
                onClick: (ev, elements) => {
                    if (elements.length) {
                        this.openRecords(rows[elements[0].index]);
                    }
                },
            },
        };
    }

    // ---------------------------------------------------------------------
    // Records behind a number
    // ---------------------------------------------------------------------

    openRecords(row, column) {
        if (row?.other || column?.other) {
            return; // "Other" is a remainder of many groups, there is no single filter for it
        }
        const parts = [row, column].filter(Boolean);
        this.action.doAction({
            type: "ir.actions.act_window",
            name: parts.length ? parts.map((part) => part.label).join(" / ") : this.data.model_label,
            res_model: this.data.model,
            views: [
                [false, "list"],
                [false, "form"],
            ],
            domain: Domain.and([this.data.domain, ...parts.map((part) => part.domain)]).toList(),
            context: { create: false },
        });
    }
}
