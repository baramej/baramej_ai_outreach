# -*- coding: utf-8 -*-
"""v1.4: persuasive sales behaviour - soft "no" is not a block, AI books the demo before handing over."""


def migrate(cr, version):
    updates = [
        ('baramej_outreach.handover_interested', 'True', 'False'),
        ('baramej_outreach.suppress_not_interested', 'True', 'False'),
        ('baramej_outreach.max_ai_replies', '3', '8'),
    ]
    for key, old, new in updates:
        cr.execute("UPDATE ir_config_parameter SET value = %s WHERE key = %s AND value = %s", (new, key, old))
    # Contacts blocked only because they said a soft "not interested" are released (explicit opt-outs stay).
    cr.execute("DELETE FROM outreach_suppression WHERE reason = 'not_interested'")
