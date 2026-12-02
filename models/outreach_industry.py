# -*- coding: utf-8 -*-
from odoo import fields, models


class OutreachIndustry(models.Model):
    _name = 'outreach.industry'
    _description = 'AI Outreach - Target Industry'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    color = fields.Integer()
    keywords = fields.Char(help='Comma separated keywords the AI uses to recognise this industry '
                                '(e.g. "real estate, property, leasing").')
    description = fields.Text(help='Short description of this market segment.')
    pain_points = fields.Text(help='Typical business problems of companies in this industry. '
                                   'The AI uses them to make each email relevant.')
    messaging_notes = fields.Text(string='Messaging Guidance',
                                  help='Tone, vocabulary and angles that resonate with this industry.')
    product_ids = fields.Many2many('outreach.product', 'outreach_industry_product_rel',
                                   'industry_id', 'product_id', string='Recommended Solutions')
    lead_count = fields.Integer(compute='_compute_lead_count')

    _name_uniq = models.Constraint('UNIQUE(name)', 'This industry already exists.')

    def _compute_lead_count(self):
        data = dict(self.env['crm.lead']._read_group(
            [('outreach_industry_id', 'in', self.ids)], ['outreach_industry_id'], ['__count']))
        for industry in self:
            industry.lead_count = data.get(industry, 0)

    def action_view_leads(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('crm.crm_lead_all_leads')
        action['domain'] = [('outreach_industry_id', '=', self.id)]
        action['context'] = {'default_outreach_industry_id': self.id}
        return action

    def _prompt_block(self):
        self.ensure_one()
        lines = ['Industry: %s' % self.name]
        if self.description:
            lines.append('About the segment: %s' % self.description)
        if self.pain_points:
            lines.append('Typical pain points:\n%s' % self.pain_points)
        if self.messaging_notes:
            lines.append('Messaging guidance: %s' % self.messaging_notes)
        if self.product_ids:
            lines.append('Best-fit solutions: %s' % ', '.join(self.product_ids.mapped('name')))
        return '\n'.join(lines)
