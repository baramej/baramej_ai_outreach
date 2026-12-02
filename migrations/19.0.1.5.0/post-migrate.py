# -*- coding: utf-8 -*-
"""v1.5: conflict-free inbound processing; AI keeps helping after handover; human take-over detection."""


def migrate(cr, version):
    # Messages waiting for the AI keep being processed by the new job.
    cr.execute("""
        UPDATE outreach_message m SET processed = TRUE WHERE direction = 'in' AND processed IS NULL
    """)
    # Handed-over prospects whose last messages were never answered (the old behaviour) get answered now.
    cr.execute("""
        UPDATE outreach_message m SET processed = FALSE
          FROM outreach_enrollment e
         WHERE m.enrollment_id = e.id AND m.direction = 'in' AND m.intent IS NULL
           AND e.state = 'handover' AND m.create_date > e.handover_date
           AND m.create_date > now() - interval '1 day'
    """)
