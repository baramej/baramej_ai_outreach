# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class OutreachEnrollWizard(models.TransientModel):
    _name = 'outreach.enroll.wizard'
    _description = 'AI Outreach - Enroll Leads in Campaign'

    campaign_id = fields.Many2one('outreach.campaign', required=True, domain=[('state', '!=', 'done')])
    lead_ids = fields.Many2many('crm.lead', string='Leads')
    research_first = fields.Boolean(string='Run AI research now',
                                    help='Research leads with a website immediately (max 20). Otherwise research '
                                         'happens automatically before the first email if enabled on the campaign.')
    lead_count = fields.Integer(compute='_compute_counts')
    valid_count = fields.Integer(compute='_compute_counts', string='With Email')

    @api.depends('lead_ids')
    def _compute_counts(self):
        for wizard in self:
            wizard.lead_count = len(wizard.lead_ids)
            wizard.valid_count = len(wizard.lead_ids.filtered('email_from'))

    def action_enroll(self):
        self.ensure_one()
        if not self.lead_ids:
            raise UserError(_('Select at least one lead.'))
        if self.research_first:
            to_research = self.lead_ids.filtered(lambda l: l.website and not l.outreach_research_date)[:20]
            if to_research:
                to_research._outreach_ai_research()
        result = self.campaign_id._enroll_leads(self.lead_ids)
        return self.campaign_id._enroll_notification(result)
