def migrate(cr, version):
    """Let this update change the access rules, which older versions installed as not updatable."""
    cr.execute("""
        UPDATE ir_model_data SET noupdate = FALSE
         WHERE module = 'raytech_bi_dashboard' AND model = 'ir.rule'
    """)
