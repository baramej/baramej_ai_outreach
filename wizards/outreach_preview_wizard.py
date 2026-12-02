# -*- coding: utf-8 -*-
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.outreach_tools import linkify, spam_score, text_to_html


class OutreachPreviewWizard(models.TransientModel):
    _name = 'outreach.preview.wizard'
    _description = 'AI Outreach - Preview AI Email'

    campaign_id = fields.Many2one('outreach.campaign', required=True)
    step_id = fields.Many2one('outreach.campaign.step', required=True, domain="[('campaign_id', '=', campaign_id)]")
    lead_id = fields.Many2one('crm.lead', required=True)
    subject = fields.Char(readonly=True)
    body_html = fields.Html(readonly=True, sanitize=True)
    spam_score = fields.Integer(readonly=True)
    spam_flags = fields.Text(readonly=True)
    notes = fields.Text(string='AI Notes', readonly=True)
    generated = fields.Boolean()

    @api.onchange('campaign_id')
    def _onchange_campaign(self):
        if self.campaign_id and self.step_id.campaign_id != self.campaign_id:
            self.step_id = self.campaign_id.step_ids[:1]

    def action_generate(self):
        self.ensure_one()
        if not self.lead_id.email_from:
            raise UserError(_('The lead has no email address.'))
        Enrollment = self.env['outreach.enrollment']
        enrollment = Enrollment.search([('campaign_id', '=', self.campaign_id.id), ('lead_id', '=', self.lead_id.id)],
                                       limit=1)
        with self.env.cr.savepoint(flush=True) as savepoint:
            if not enrollment:
                enrollment = Enrollment.create({
                    'campaign_id': self.campaign_id.id, 'lead_id': self.lead_id.id,
                    'email': self.lead_id.email_from, 'state': 'queued',
                })
            generated = enrollment._generate_outreach(self.step_id, purpose='preview')
            savepoint.rollback()  # nothing is kept except the result shown
        score, flags = spam_score(generated['subject'], generated['body'])
        signature = self.campaign_id._get_signature() or ''
        self.write({
            'subject': generated['subject'],
            'body_html': Markup(linkify(text_to_html(generated['body']))) + Markup('<div>%s</div>') % Markup(signature),
            'spam_score': score,
            'spam_flags': '\n'.join(flags) or _('No issues detected.'),
            'notes': generated['ai_vals'].get('ai_summary') or '',
            'generated': True,
        })
        return {
            'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id,
            'view_mode': 'form', 'target': 'new',
        }
