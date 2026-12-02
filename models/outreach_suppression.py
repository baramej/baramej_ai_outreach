# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.tools import email_normalize


class OutreachSuppression(models.Model):
    _name = 'outreach.suppression'
    _description = 'AI Outreach - Suppression List (Do Not Contact)'
    _order = 'create_date desc'
    _rec_name = 'email'

    email = fields.Char(string='Email / Domain / Phone', required=True, index=True,
                        help='Email address, a domain such as "@competitor.com" to block a whole company, '
                             'or a WhatsApp number such as +96891234567.')
    is_domain = fields.Boolean(compute='_compute_is_domain', store=True, string='Whole Domain')
    reason = fields.Selection([
        ('unsubscribed', 'Unsubscribed'),
        ('bounced', 'Hard Bounce'),
        ('complaint', 'Complaint / Spam Report'),
        ('not_interested', 'Not Interested'),
        ('customer', 'Existing Customer'),
        ('competitor', 'Competitor'),
        ('manual', 'Manual'),
    ], required=True, default='manual', index=True)
    note = fields.Char()
    campaign_id = fields.Many2one('outreach.campaign', string='Source Campaign', ondelete='set null')
    create_date = fields.Datetime(string='Added On', readonly=True)

    _email_uniq = models.Constraint('UNIQUE(email)', 'This email or domain is already suppressed.')

    @api.depends('email')
    def _compute_is_domain(self):
        for rec in self:
            rec.is_domain = bool(rec.email and rec.email.startswith('@'))

    @api.model
    def _normalize(self, value):
        value = (value or '').strip().lower()
        if value.startswith('@'):
            return value
        if '@' not in value:
            digits = ''.join(c for c in value if c.isdigit())
            return ('+' + digits) if digits else value
        return email_normalize(value) or value

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('email'):
                vals['email'] = self._normalize(vals['email'])
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('email'):
            vals['email'] = self._normalize(vals['email'])
        return super().write(vals)

    @api.model
    def _is_suppressed(self, email):
        email = email_normalize(email or '')
        if not email:
            return True
        domain = '@' + email.split('@')[-1]
        return bool(self.sudo().search_count([('email', 'in', [email, domain])], limit=1))

    @api.model
    def _is_phone_suppressed(self, digits):
        digits = ''.join(c for c in (digits or '') if c.isdigit())
        if not digits:
            return False
        return bool(self.sudo().search_count([('email', '=', '+' + digits)], limit=1))

    @api.model
    def _add(self, email, reason, campaign=None, note=None):
        email = self._normalize(email)
        if not email:
            return self.browse()
        existing = self.sudo().search([('email', '=', email)], limit=1)
        if existing:
            return existing
        return self.sudo().create({
            'email': email, 'reason': reason, 'note': note,
            'campaign_id': campaign.id if campaign else False,
        })
