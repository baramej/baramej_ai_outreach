# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.tools import html2plaintext

CATEGORIES = [
    ('company', 'Company Profile'),
    ('product', 'Product Details'),
    ('faq', 'FAQ'),
    ('objection', 'Objection Handling'),
    ('case_study', 'Case Study / Reference'),
    ('policy', 'Policy & Guardrails'),
    ('process', 'Process (Implementation, Support)'),
    ('other', 'Other'),
]


class OutreachKnowledge(models.Model):
    _name = 'outreach.knowledge'
    _description = 'AI Outreach - Knowledge Base Article'
    _order = 'priority desc, sequence, name'

    name = fields.Char(string='Title', required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    category = fields.Selection(CATEGORIES, required=True, default='faq', index=True)
    priority = fields.Selection([('0', 'Normal'), ('1', 'Important')], default='0',
                                help='Important articles are always included first in the AI context.')
    product_id = fields.Many2one('outreach.product', string='Related Solution',
                                 help='If set, the article is only used when this solution is relevant.')
    content = fields.Html(required=True, sanitize=True)
    content_text = fields.Text(compute='_compute_content_text', store=True)
    char_count = fields.Integer(compute='_compute_content_text', store=True)
    usage_note = fields.Char(help='Internal note: when should this article be used?')

    @api.depends('content')
    def _compute_content_text(self):
        for article in self:
            text = html2plaintext(article.content or '').strip()
            article.content_text = text
            article.char_count = len(text)

    @api.model
    def _build_context(self, products=None, max_chars=24000):
        """Compile the knowledge base into a prompt section."""
        domain = ['|', ('product_id', '=', False), ('product_id', 'in', (products or self.env['outreach.product']).ids)]
        if products is None:
            domain = []
        articles = self.search(domain)
        label = dict(CATEGORIES)
        chunks, total = [], 0
        for article in articles:
            chunk = '## [%s] %s\n%s' % (label.get(article.category), article.name, article.content_text or '')
            if total + len(chunk) > max_chars:
                break
            chunks.append(chunk)
            total += len(chunk)
        return '\n\n'.join(chunks)
