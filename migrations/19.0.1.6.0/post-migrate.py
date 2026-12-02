# -*- coding: utf-8 -*-
"""v1.6: WAHA / Evolution engine choice, Whisper voice notes, email + WhatsApp sample campaigns."""


def migrate(cr, version):
    # Existing gateways keep running on WAHA.
    cr.execute("UPDATE outreach_whatsapp_gateway SET provider = 'waha' WHERE provider IS NULL")
    # Rename the original sample so it sits next to the new WhatsApp sample (only if the user kept the name).
    cr.execute("""
        UPDATE outreach_campaign c SET name = 'Email - Property Management (Sample)'
          FROM ir_model_data d
         WHERE d.module = 'baramej_ai_outreach' AND d.name = 'campaign_sample_property'
           AND d.model = 'outreach.campaign' AND d.res_id = c.id
           AND c.name = 'Real Estate - Property Management (Sample)'
    """)
