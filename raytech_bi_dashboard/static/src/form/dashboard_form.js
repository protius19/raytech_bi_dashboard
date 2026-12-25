/** @odoo-module **/

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { FormController } from "@web/views/form/form_controller";
import { formView } from "@web/views/form/form_view";

const MENU_FIELDS = ["show_in_menu", "menu_name", "menu_parent_id", "menu_sequence", "name", "active"];

/** Refreshes the menu bar when saving a dashboard changed its menu item. */
export class BiDashboardFormController extends FormController {
    setup() {
        super.setup();
        this.menuService = useService("menu");
    }

    async onRecordSaved(record, changes) {
        await super.onRecordSaved(...arguments);
        if (MENU_FIELDS.some((name) => name in (changes || {}))) {
            await this.menuService.reload();
        }
    }
}

registry.category("views").add("raytech_bi_dashboard_form", {
    ...formView,
    Controller: BiDashboardFormController,
});
