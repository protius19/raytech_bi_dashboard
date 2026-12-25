/** @odoo-module **/

import { Component, proxy, t, useProps } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";
import { ModelFieldSelector } from "@web/core/model_field_selector/model_field_selector";
import { useService } from "@web/core/utils/hooks";
import { BiFilterEditor } from "./filter_editor";
import { FIELD_TYPES, TYPES, hasValue } from "./filter_value";

/** Name, type and default value of a filter, and the field it uses in each widget. */
export class BiFilterDialog extends Component {
    static template = "raytech_bi_dashboard.FilterDialog";
    static components = { Dialog, BiFilterEditor, ModelFieldSelector };
    props = useProps({
        filter: t.or([t.object(), t.literal(null)]).optional(),
        lines: t.array(),
        loadOptions: t.function(),
        onSave: t.function(),
        onRemove: t.function(),
        close: t.function(),
    });

    setup() {
        this.notification = useService("notification");
        this.types = TYPES;
        const filter = this.props.filter || {};
        this.state = proxy({
            name: filter.name || "",
            type: filter.type || "date",
            default: filter.default || null,
            maps: { ...(filter.maps || {}) },
            saving: false,
        });
    }

    get title() {
        return this.props.filter ? _t("Edit Filter") : _t("Add Filter");
    }

    get lines() {
        return this.props.lines.filter((line) => line.model);
    }

    get canSave() {
        return this.state.name.trim() && !this.state.saving;
    }

    /** Fields to offer: those of the right type, and those that lead to other records. */
    acceptField(field) {
        return FIELD_TYPES[this.state.type].includes(field.type) || Boolean(field.relation);
    }

    setType(type) {
        Object.assign(this.state, { type, default: null, maps: {} });
    }

    setPath(line, path, fieldInfo) {
        const type = fieldInfo?.fieldDef?.type;
        if (!path) {
            delete this.state.maps[line.id];
            return;
        }
        if (!FIELD_TYPES[this.state.type].includes(type)) {
            this.notification.add(
                {
                    date: _t("Choose a date field for this filter."),
                    number: _t("Choose a number field for this filter."),
                    text: _t("Choose a text, a choice or a related record for this filter."),
                }[this.state.type],
                { type: "warning" }
            );
            // Draws the previous field again
            this.state.maps = { ...this.state.maps };
            return;
        }
        this.state.maps[line.id] = path;
        // The other widgets on the same records most likely need the same field
        for (const other of this.lines) {
            if (other.model === line.model && !(other.id in this.state.maps)) {
                this.state.maps[other.id] = path;
            }
        }
    }

    loadOptions(search) {
        return this.props.loadOptions({ ...this.state.maps }, search);
    }

    onDefaultChange(value) {
        this.state.default = hasValue(this.state.type, value) ? value : null;
    }

    async save() {
        this.state.saving = true;
        try {
            await this.props.onSave({
                name: this.state.name.trim(),
                filter_type: this.state.type,
                default_value: this.state.default || false,
                maps: { ...this.state.maps },
            });
            this.props.close();
        } finally {
            this.state.saving = false;
        }
    }

    async remove() {
        await this.props.onRemove();
        this.props.close();
    }
}
