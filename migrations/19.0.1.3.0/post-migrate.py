# -*- coding: utf-8 -*-
"""v1.3: natural WhatsApp messages (no opt-out line by default), faster replies, acknowledge before handover."""


def migrate(cr, version):
    cr.execute("""
        DELETE FROM ir_config_parameter
         WHERE key = 'baramej_outreach.wa_optout_line'
           AND value = 'Reply STOP if you prefer not to receive messages from us.'
    """)
    cr.execute("DELETE FROM ir_model_data WHERE module = 'baramej_ai_outreach' AND name = 'param_wa_optout'")
    cr.execute("""
        UPDATE ir_config_parameter SET value = '3'
         WHERE key = 'baramej_outreach.reply_debounce_seconds' AND value = '6'
    """)
    cr.execute("""
        INSERT INTO ir_config_parameter (key, value, create_date, write_date)
        SELECT 'baramej_outreach.handover_ack', 'True', now(), now()
         WHERE NOT EXISTS (SELECT 1 FROM ir_config_parameter WHERE key = 'baramej_outreach.handover_ack')
    """)
