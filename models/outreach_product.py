# -*- coding: utf-8 -*-
from odoo import fields, models


class OutreachProduct(models.Model):
    _name = 'outreach.product'
    _description = 'AI Outreach - Solution / Product Offering'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    color = fields.Integer()
    tagline = fields.Char(help='One-line value proposition.')
    description = fields.Text(help='What the solution is and how it works.')
    key_benefits = fields.Text(help='One benefit per line. Used by the AI to write value statements.')
    features = fields.Text(string='Key Features', help='One feature per line.')
    differentiators = fields.Text(help='Why Baramej rather than a competitor (certifications, local presence, etc.).')
    proof_points = fields.Text(string='Proof Points / Case Studies',
                               help='Real, approved references or results. Leave empty rather than invent.')
    ideal_customer = fields.Text(string='Ideal Customer Profile')
    industry_ids = fields.Many2many('outreach.industry', 'outreach_industry_product_rel',
                                    'product_id', 'industry_id', string='Target Industries')
    landing_url = fields.Char(string='Landing Page URL')
    brochure_url = fields.Char(string='Brochure / Profile URL',
                               help='Link shared by the AI when a prospect asks for more information.')
    attachment_ids = fields.Many2many('ir.attachment', string='Brochures',
                                      help='Optional files that can be attached to replies when a prospect '
                                           'explicitly asks for documents.')

    def _prompt_block(self):
        lines = []
        for product in self:
            block = ['### %s' % product.name]
            if product.tagline:
                block.append('Value proposition: %s' % product.tagline)
            if product.description:
                block.append('Description: %s' % product.description)
            if product.key_benefits:
                block.append('Benefits:\n%s' % product.key_benefits)
            if product.features:
                block.append('Features:\n%s' % product.features)
            if product.differentiators:
                block.append('Differentiators:\n%s' % product.differentiators)
            if product.proof_points:
                block.append('Approved proof points:\n%s' % product.proof_points)
            if product.ideal_customer:
                block.append('Ideal customer: %s' % product.ideal_customer)
            if product.industry_ids:
                block.append('Target industries: %s' % ', '.join(product.industry_ids.mapped('name')))
            if product.brochure_url:
                block.append('Brochure link (may be shared on request): %s' % product.brochure_url)
            if product.landing_url:
                block.append('Web page: %s' % product.landing_url)
            lines.append('\n'.join(block))
        return '\n\n'.join(lines)
