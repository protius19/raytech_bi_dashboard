from . import controllers
from . import models


def uninstall_hook(env):
    """Menus made from dashboards have no XML ID, so Odoo would leave them behind."""
    dashboards = env["raytech.bi.dashboard"].with_context(active_test=False).search([])
    dashboards._remove_menu()
