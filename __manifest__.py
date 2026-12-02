# -*- coding: utf-8 -*-
{
    'name': 'Baramej AI Sales Outreach',
    'version': '19.0.1.6.0',
    'category': 'Sales/CRM',
    'summary': 'Autonomous AI SDR powered by xAI Grok: email + WhatsApp sequences, '
               'AI personalisation, auto-replies from a knowledge base, follow-ups '
               'and human handover - all inside Odoo CRM.',
    'description': """
Baramej AI Sales Outreach
=========================
An end-to-end, AI-driven outbound sales engine built on Odoo CRM.

* Multi-step email campaigns (sequences) with send windows, daily limits and warm-up
* xAI Grok writes every email, personalised by lead, industry, product and research
* Cold-email framework library (PAS, AIDA, BAB, value-first, social proof, break-up...)
* AI lead research from the prospect's website, fit scoring and industry detection
* Inbound reply detection, AI intent / sentiment classification and auto-replies
  grounded in your knowledge base
* Automatic follow-ups until a human is needed, then smart handover with
  activity, summary and suggested reply
* Approval queue, spam-score guard, A/B subject testing
* Open / click tracking (optional), one-click unsubscribe, suppression list
* Engagement scoring, analytics dashboard, AI cost tracking, daily digest
* WhatsApp channel through a self-hosted WhatsApp Web gateway - choose WAHA or
  Evolution API v2 per number: mixed email + WhatsApp sequences, AI replies on
  WhatsApp, files / company profile, read receipts, STOP opt-out, hot-lead
  WhatsApp alerts to salespeople, inbound leads from unknown numbers
* Voice notes transcribed with Whisper (self-hosted or OpenAI-compatible) and
  answered by the AI
* Ready-made sample campaigns: one email sequence and one WhatsApp sequence
""",
    'author': 'Baramej - Business & Digital Technology Center L.L.C',
    'website': 'https://www.baramej.com',
    'license': 'LGPL-3',
    'depends': ['crm', 'mail'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/ir_config_parameter_data.xml',
        'data/mail_activity_type_data.xml',
        'data/crm_tag_data.xml',
        'data/outreach_industry_data.xml',
        'data/outreach_product_data.xml',
        'data/outreach_knowledge_data.xml',
        'data/outreach_template_data.xml',
        'data/outreach_campaign_data.xml',
        'data/ir_cron_data.xml',
        'views/outreach_public_templates.xml',
        'views/outreach_industry_views.xml',
        'views/outreach_product_views.xml',
        'views/outreach_knowledge_views.xml',
        'views/outreach_template_views.xml',
        'views/outreach_message_views.xml',
        'views/outreach_enrollment_views.xml',
        'views/outreach_campaign_views.xml',
        'views/outreach_suppression_views.xml',
        'views/outreach_ai_log_views.xml',
        'views/outreach_whatsapp_gateway_views.xml',
        'views/crm_lead_views.xml',
        'views/res_config_settings_views.xml',
        'wizards/outreach_enroll_wizard_views.xml',
        'wizards/outreach_preview_wizard_views.xml',
        'views/outreach_dashboard_action.xml',
        'views/menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'baramej_ai_outreach/static/src/dashboard/**/*',
        ],
    },
    'images': ['static/description/icon.png'],
    'installable': True,
    'application': True,
}
