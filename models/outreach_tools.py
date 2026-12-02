# -*- coding: utf-8 -*-
"""Stateless helpers used across the outreach engine."""
import hashlib
import hmac
import ipaddress
import json
import logging
import re
import socket
from urllib.parse import urlparse

from markupsafe import Markup, escape

_logger = logging.getLogger(__name__)

ARABIC_RE = re.compile(r'[؀-ۿ]')
URL_IN_HREF_RE = re.compile(r'href=(["\'])(https?://[^"\']+)\1', re.IGNORECASE)
PLACEHOLDER_RE = re.compile(r'{{\s*([a-z_]+)\s*}}')

SPAM_TRIGGERS = [
    'free', 'guarantee', 'guaranteed', 'act now', 'limited time', 'click here',
    'buy now', 'winner', 'risk-free', 'risk free', 'urgent', 'no obligation',
    'special promotion', 'cash', 'cheap', 'offer expires', 'order now',
    '100%', '$$$', 'double your', 'earn money', 'best price', 'lowest price',
    'once in a lifetime', 'congratulations', 'dear friend', 'increase sales',
    'no cost', 'not spam', 'this is not spam', 'unsubscribe now', 'exclusive deal',
]


def is_arabic(text):
    if not text:
        return False
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    arabic = sum(1 for c in letters if ARABIC_RE.match(c))
    return arabic / len(letters) > 0.3


def text_to_html(text):
    """Convert AI plain text (paragraphs separated by blank lines) to safe HTML."""
    text = (text or '').strip().replace('\r\n', '\n')
    if not text:
        return Markup('')
    paragraphs = [p.strip() for p in re.split(r'\n\s*\n', text) if p.strip()]
    html_parts = []
    for para in paragraphs:
        lines = [escape(line) for line in para.split('\n')]
        html_parts.append(Markup('<p style="margin:0 0 14px 0;">%s</p>') % Markup('<br/>').join(lines))
    return Markup('').join(html_parts)


def wrap_email_html(body_html, signature_html='', footer_html='', rtl=False):
    direction = 'rtl' if rtl else 'ltr'
    align = 'right' if rtl else 'left'
    parts = [
        Markup('<div dir="%s" style="font-family:Arial,Helvetica,sans-serif;font-size:14px;'
               'line-height:1.55;color:#1f2933;text-align:%s;max-width:640px;">') % (direction, align),
        Markup(body_html or ''),
    ]
    if signature_html:
        parts.append(Markup('<div style="margin-top:6px;">%s</div>') % Markup(signature_html))
    if footer_html:
        parts.append(Markup('<div style="margin-top:22px;font-size:11px;color:#8a94a6;">%s</div>')
                     % Markup(footer_html))
    parts.append(Markup('</div>'))
    return Markup('').join(parts)


def spam_score(subject, body_text):
    """Heuristic deliverability score. 0 = clean, higher = riskier."""
    subject = subject or ''
    body_text = body_text or ''
    flags = []
    score = 0
    haystack = ('%s %s' % (subject, body_text)).lower()
    for word in SPAM_TRIGGERS:
        if word in haystack:
            score += 1
            flags.append('Trigger phrase: "%s"' % word)
    caps_words = [w for w in re.findall(r'\b[A-Z]{4,}\b', '%s %s' % (subject, body_text))
                  if w not in ('ERP', 'CRM', 'ODOO', 'HTTP', 'HTTPS', 'ISO', 'VAT', 'SAAS', 'OMAN')]
    if len(caps_words) > 1:
        score += 1
        flags.append('Excessive CAPITALS (%s)' % ', '.join(caps_words[:3]))
    if body_text.count('!') > 1 or '!' in subject:
        score += 1
        flags.append('Exclamation marks')
    links = len(re.findall(r'https?://', body_text))
    if links > 2:
        score += links - 2
        flags.append('%s links (keep cold emails to 1-2)' % links)
    words = len(body_text.split())
    if words > 220:
        score += 1
        flags.append('Long email (%s words)' % words)
    if len(subject) > 70:
        score += 1
        flags.append('Long subject (%s chars)' % len(subject))
    if subject and subject.isupper():
        score += 2
        flags.append('Subject in capitals')
    if re.search(r'[$€£]\s?\d', haystack):
        score += 1
        flags.append('Prices / currency in a cold email')
    return score, flags


def render_placeholders(text, values):
    def repl(match):
        return str(values.get(match.group(1), '') or '')
    return PLACEHOLDER_RE.sub(repl, text or '')


def parse_json(content):
    """Robustly extract a JSON object from an LLM answer."""
    if not content:
        return {}
    content = content.strip()
    if content.startswith('```'):
        content = re.sub(r'^```[a-zA-Z]*\s*', '', content)
        content = re.sub(r'\s*```$', '', content)
    try:
        data = json.loads(content)
        return data if isinstance(data, dict) else {'value': data}
    except ValueError:
        pass
    start, end = content.find('{'), content.rfind('}')
    if start != -1 and end > start:
        try:
            return json.loads(content[start:end + 1])
        except ValueError:
            _logger.warning('Could not parse AI JSON answer: %s', content[:500])
    return {}


def sign(secret, value):
    return hmac.new((secret or '').encode(), (value or '').encode(), hashlib.sha256).hexdigest()[:24]


def check_signature(secret, value, signature):
    return hmac.compare_digest(sign(secret, value), signature or '')


def is_public_url(url):
    """Basic SSRF guard: only http(s) URLs that resolve to public addresses."""
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            return False
        for info in socket.getaddrinfo(parsed.hostname, None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
        return True
    except (ValueError, socket.gaierror, UnicodeError):
        return False


def fetch_website_text(url, max_chars=8000, timeout=12):
    """Download a public web page and return (title, description, visible text)."""
    import requests
    from lxml import html as lxml_html

    if not url:
        return '', '', ''
    if not re.match(r'^https?://', url, re.IGNORECASE):
        url = 'https://' + url.strip()
    if not is_public_url(url):
        raise ValueError('URL is not a public web address: %s' % url)
    response = requests.get(url, timeout=timeout, headers={
        'User-Agent': 'Mozilla/5.0 (compatible; BaramejOutreachBot/1.0; +https://www.baramej.com)',
        'Accept-Language': 'en,ar;q=0.8',
    }, stream=True)
    response.raise_for_status()
    raw = response.raw.read(1_500_000, decode_content=True)
    doc = lxml_html.fromstring(raw)
    for bad in doc.xpath('//script|//style|//noscript|//svg|//iframe'):
        bad.drop_tree()
    title = (doc.findtext('.//title') or '').strip()
    desc = doc.xpath('string(//meta[@name="description"]/@content)') or ''
    text = re.sub(r'\s+', ' ', doc.text_content() or '').strip()
    return title[:300], desc[:500].strip(), text[:max_chars]


def html_links_tracked(body_html, make_url):
    """Replace every http(s) href with the URL returned by make_url(original)."""
    def repl(match):
        quote, original = match.group(1), match.group(2)
        return 'href=%s%s%s' % (quote, make_url(original), quote)
    return URL_IN_HREF_RE.sub(repl, str(body_html or ''))


def linkify(html_text):
    """Turn bare URLs in already escaped HTML into anchors (AI writes plain text)."""
    return re.sub(
        r'(?<!["\'=])(https?://[^\s<]+[^\s<.,;:!?)\]])',
        r'<a href="\1" style="color:#1a56db;">\1</a>',
        str(html_text or ''),
    )
