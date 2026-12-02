# -*- coding: utf-8 -*-
from odoo import api, fields, models

FRAMEWORKS = [
    ('pas', 'PAS - Problem / Agitate / Solution'),
    ('aida', 'AIDA - Attention / Interest / Desire / Action'),
    ('bab', 'BAB - Before / After / Bridge'),
    ('value_first', 'Value-First Insight'),
    ('question', 'Question-Led Opener'),
    ('social_proof', 'Social Proof / Case Study'),
    ('trigger', 'Trigger Event / Compliance'),
    ('bump', 'Bump / Gentle Nudge'),
    ('value_add', 'Value-Add Resource'),
    ('pivot', 'New Angle / Product Pivot'),
    ('referral', 'Referral Ask'),
    ('breakup', 'Break-up Email'),
    ('custom', 'Custom'),
]

STEP_TYPES = [
    ('initial', 'First Touch'),
    ('follow_up', 'Follow-up'),
    ('breakup', 'Break-up / Last Touch'),
]

TONES = [
    ('professional', 'Professional'),
    ('consultative', 'Consultative'),
    ('friendly', 'Friendly & Warm'),
    ('executive', 'Executive Brief'),
    ('direct', 'Direct & Concise'),
]

CTA_STYLES = [
    ('soft_question', 'Soft interest question ("Worth a look?")'),
    ('meeting', 'Ask for a 15-20 min call'),
    ('demo', 'Offer a tailored demo'),
    ('resource', 'Offer a resource / brochure'),
    ('referral', 'Ask for the right person'),
    ('none', 'No explicit CTA'),
]


class OutreachTemplate(models.Model):
    _name = 'outreach.template'
    _description = 'AI Outreach - Cold Email Framework / Template'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    color = fields.Integer()
    framework = fields.Selection(FRAMEWORKS, required=True, default='pas')
    step_type = fields.Selection(STEP_TYPES, required=True, default='initial')
    description = fields.Text(string='When to use')
    use_ai = fields.Boolean(string='AI Writes the Email', default=True,
                            help='If unchecked, the static subject / body below are used with placeholders.')
    structure = fields.Text(string='AI Structure Instructions',
                            help='Section-by-section blueprint the AI must follow.')
    subject_guidelines = fields.Text(default='Max 6 words, lowercase feel, no clickbait, no exclamation marks, '
                                             'reference the prospect or their problem.')
    example_subject = fields.Char(help='Gold-standard example to imitate (style only).')
    example_body = fields.Text(help='Gold-standard example to imitate (style only - never copied verbatim).')
    tone = fields.Selection(TONES, default='professional')
    cta_style = fields.Selection(CTA_STYLES, string='Call To Action', default='soft_question')
    word_min = fields.Integer(string='Min Words', default=50)
    word_max = fields.Integer(string='Max Words', default=120)
    static_subject = fields.Char(help='Used when AI is disabled. Placeholders: {{first_name}}, {{company}}, '
                                      '{{product}}, {{industry}}, {{sender_name}}, {{city}}')
    static_body = fields.Text(help='Used when AI is disabled. Same placeholders as the subject.')

    sent_count = fields.Integer(compute='_compute_stats')
    reply_count = fields.Integer(compute='_compute_stats')
    reply_rate = fields.Float(compute='_compute_stats', digits=(5, 1))

    def _compute_stats(self):
        Message = self.env['outreach.message']
        sent = dict(Message._read_group(
            [('template_id', 'in', self.ids), ('direction', '=', 'out'), ('state', '=', 'sent')],
            ['template_id'], ['__count']))
        replied = dict(Message._read_group(
            [('template_id', 'in', self.ids), ('direction', '=', 'out'), ('state', '=', 'sent'),
             ('got_reply', '=', True)],
            ['template_id'], ['__count']))
        for template in self:
            template.sent_count = sent.get(template, 0)
            template.reply_count = replied.get(template, 0)
            template.reply_rate = (template.reply_count / template.sent_count * 100.0) if template.sent_count else 0.0

    def action_view_messages(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': self.name, 'res_model': 'outreach.message',
            'view_mode': 'list,form', 'domain': [('template_id', '=', self.id), ('direction', '=', 'out')],
        }

    def _prompt_block(self):
        self.ensure_one()
        frameworks = dict(FRAMEWORKS)
        ctas = dict(CTA_STYLES)
        lines = [
            'Framework: %s' % frameworks.get(self.framework),
            'Length: %s-%s words for the body (excluding signature).' % (self.word_min, self.word_max),
            'Tone: %s' % dict(TONES).get(self.tone, 'Professional'),
            'Call to action: %s' % ctas.get(self.cta_style),
        ]
        if self.structure:
            lines.append('Structure to follow:\n%s' % self.structure)
        if self.subject_guidelines:
            lines.append('Subject line rules: %s' % self.subject_guidelines)
        if self.example_subject or self.example_body:
            lines.append('Style reference (imitate the style, NEVER copy the wording):\nSubject: %s\n%s'
                         % (self.example_subject or '', self.example_body or ''))
        return '\n'.join(lines)

    @api.depends('name', 'framework')
    def _compute_display_name(self):
        for template in self:
            template.display_name = template.name
