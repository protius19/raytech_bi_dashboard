/** @odoo-module **/

import { Component, useState } from "@odoo/owl";
import { BiFilterEditor } from "./filter_editor";
import { describeValue, hasValue } from "./filter_value";
import { BiPopover } from "./popover";

/** One filter above the dashboard. */
export class BiFilterPill extends Component {
    static template = "raytech_bi_dashboard.FilterPill";
    static components = { BiPopover, BiFilterEditor };
    static props = {
        filter: Object,
        value: { type: [Object, { value: null }], optional: true },
        editing: Boolean,
        onApply: Function,
        onEdit: Function,
        loadOptions: Function,
    };

    setup() {
        this.draft = useState({ value: null });
    }

    get isActive() {
        return hasValue(this.props.filter.type, this.props.value);
    }

    get label() {
        return describeValue(this.props.filter.type, this.props.value);
    }

    get isConnected() {
        return Object.keys(this.props.filter.maps).length > 0;
    }

    get icon() {
        return { date: "fa-calendar", number: "fa-hashtag", text: "fa-font" }[this.props.filter.type];
    }

    onChange(value, done, close) {
        this.draft.value = value;
        if (done) {
            this.apply(close);
        }
    }

    apply(close) {
        // Nothing changed when the draft is empty: keep the value
        if (this.draft.value) {
            this.props.onApply(hasValue(this.props.filter.type, this.draft.value) ? this.draft.value : null);
        }
        this.draft.value = null;
        close();
    }

    clear(close) {
        this.draft.value = null;
        this.props.onApply(null);
        close();
    }
}
