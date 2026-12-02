"""Bounded, unauthenticated public-page reader. No login, JS execution or challenge bypass."""
from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import re
import socket
import ssl
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

from .taobao import CommerceError, money

USER_AGENT = 'PlanAIPriceReader/1.0'
MAX_BYTES = 2 * 1024 * 1024


class PageError(CommerceError):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def normalized_url(raw):
    raw = raw.strip()
    if len(raw) > 2048 or re.search(r'[\x00-\x20\\]', raw):
        raise CommerceError('商品链接格式无效')
    try:
        p = urlsplit(raw)
        host = (p.hostname or '').encode('idna').decode('ascii').lower().rstrip('.')
        port = p.port
    except (ValueError, UnicodeError):
        raise CommerceError('商品链接格式无效') from None
    if p.scheme not in {'https', 'http'} or not host or p.username or p.password or port not in {None, 80, 443}:
        raise CommerceError('请填写不含账号密码的公开 HTTP(S) 商品链接，端口仅允许80或443')
    if host == 'localhost' or '.' not in host or host.endswith(('.localhost', '.local', '.internal')):
        raise CommerceError('不允许访问本机或内网地址')
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and (not address.is_global or address.is_multicast):
        raise CommerceError('不允许访问本机或内网地址')
    query = p.query
    # Keep stable item identity, never retain login/share tracking parameters on major marketplaces.
    ids = parse_qs(query)
    if host in {'item.taobao.com', 'detail.tmall.com'} and re.fullmatch(r'\d+', ids.get('id', [''])[0]):
        query = urlencode({'id': ids['id'][0]})
    if host in {'mobile.yangkeduo.com', 'mobile.pinduoduo.com'} and 'goods_id' in ids:
        query = urlencode({'goods_id': ids['goods_id'][0]})
    netloc = host + (f':{port}' if port and port != (443 if p.scheme == 'https' else 80) else '')
    return urlunsplit((p.scheme, netloc, p.path or '/', query, ''))


def platform_for(url):
    host = urlsplit(url).hostname or ''
    for domain, label in [('tmall.com', '天猫'), ('taobao.com', '淘宝'), ('jd.com', '京东'),
                          ('pinduoduo.com', '拼多多'), ('yangkeduo.com', '拼多多'), ('suning.com', '苏宁'),
                          ('vip.com', '唯品会'), ('douyin.com', '抖音')]:
        if host == domain or host.endswith('.' + domain):
            return label
    return '公开网站'


def public_addresses(host, port):
    try:
        addresses = list(dict.fromkeys(r[4][0] for r in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)))
    except OSError:
        raise PageError('network_error', '域名解析失败') from None
    if not addresses or any(not ipaddress.ip_address(a).is_global or ipaddress.ip_address(a).is_multicast for a in addresses):
        raise PageError('blocked_url', '链接解析到非公开网络，已拒绝访问')
    return addresses


@dataclass
class Page:
    url: str
    status: int
    headers: dict
    body: bytes


def request_page(url, *, limit=MAX_BYTES):
    p = urlsplit(normalized_url(url))
    port = p.port or (443 if p.scheme == 'https' else 80)
    addresses = public_addresses(p.hostname, port)
    # Connect to the validated address itself, with TLS hostname verification. A second
    # DNS resolution inside HTTP clients would reopen DNS-rebinding/SSRF vulnerabilities.
    conn = http.client.HTTPConnection(p.hostname, port=port, timeout=10)
    try:
        sock = socket.create_connection((addresses[0], port), timeout=10)
        conn.sock = sock
        if p.scheme == 'https':
            conn.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=p.hostname)
        conn.request('GET', urlunsplit(('', '', p.path or '/', p.query, '')),
                     headers={'User-Agent': USER_AGENT, 'Accept': 'text/html,application/xhtml+xml,text/plain', 'Accept-Encoding': 'identity'})
        response = conn.getresponse()
        headers = {k.lower(): v for k, v in response.getheaders()}
        if headers.get('content-encoding', 'identity').lower() not in {'', 'identity'}:
            raise PageError('unsupported', '页面采用暂不支持的压缩响应')
        body = bytearray()
        deadline = time.monotonic() + 15
        while True:
            if time.monotonic() > deadline:
                raise PageError('network_error', '页面读取超时')
            chunk = response.read1(min(65536, limit + 1 - len(body)))
            if not chunk:
                break
            body.extend(chunk)
            if len(body) > limit:
                raise PageError('too_large', '页面超过读取大小限制')
        return Page(url, response.status, headers, bytes(body))
    except (OSError, http.client.HTTPException):
        raise PageError('network_error', '页面连接失败或超时') from None
    finally:
        conn.close()


def decode_page(page):
    match = re.search(r'charset\s*=\s*["\']?([\w-]+)', page.headers.get('content-type', ''), re.I)
    if not match:
        match = re.search(r'charset\s*=\s*["\']?([\w-]+)', page.body[:4096].decode('ascii', 'ignore'), re.I)
    encoding = match.group(1) if match else 'utf-8'
    try:
        return page.body.decode(encoding, 'replace')
    except LookupError:
        return page.body.decode('utf-8', 'replace')


class PublicReader:
    def __init__(self, fetch=request_page):
        self.fetch = fetch
        self.robots = {}
        self.last_access = {}

    def _allowed(self, url):
        p = urlsplit(url)
        origin = f'{p.scheme}://{p.netloc}'
        if origin not in self.robots:
            page = self.fetch(origin + '/robots.txt', limit=128 * 1024)
            if page.status == 404:
                self.robots[origin] = None
            elif page.status == 200:
                parser = RobotFileParser()
                text = decode_page(page)
                if '<html' in text.lower() or '<!doctype' in text.lower():
                    raise PageError('robots_unavailable', '站点未返回可核查的 robots 规则')
                parser.parse(text.splitlines())
                self.robots[origin] = parser
            else:
                raise PageError('robots_unavailable', '站点 robots 规则暂不可读，请使用允许的接口或人工记录')
        parser = self.robots[origin]
        if parser and not parser.can_fetch(USER_AGENT, url):
            raise PageError('robots_denied', '站点 robots 规则不允许自动采集此页面')
        interval = max(1, (parser.crawl_delay(USER_AGENT) or 0) if parser else 0)
        if parser:
            rate = parser.request_rate(USER_AGENT)
            if rate and rate.requests:
                interval = max(interval, rate.seconds / rate.requests)
        if interval > 10:
            raise PageError('rate_limited', '站点要求较长采集间隔，请使用授权数据源或人工记录')
        if self.fetch is request_page:
            time.sleep(max(0, interval - (time.monotonic() - self.last_access.get(origin, 0))))
        self.last_access[origin] = time.monotonic()

    def read(self, url):
        url = normalized_url(url)
        for _ in range(4):
            host = urlsplit(url).hostname or ''
            if re.search(r'(^|\.)(login|passport|sso|auth|account)\.', host) or re.search(r'/(login|signin|passport)(?:[/.?]|$)', urlsplit(url).path, re.I):
                raise PageError('login_required', '页面要求登录，未采集价格')
            self._allowed(url)
            page = self.fetch(url)
            if page.status in {301, 302, 303, 307, 308}:
                location = page.headers.get('location')
                if not location:
                    raise PageError('unavailable', '页面跳转缺少目标地址')
                target = normalized_url(urljoin(url, location))
                if urlsplit(url).scheme == 'https' and urlsplit(target).scheme == 'http':
                    raise PageError('blocked_url', '页面跳转降低了连接安全性')
                url = target
                continue
            if page.status in {401, 403, 429}:
                raise PageError('restricted', f'站点限制访问（HTTP {page.status}），未采集价格')
            if page.status != 200:
                raise PageError('unavailable', f'页面不可用（HTTP {page.status}）')
            if not any(t in page.headers.get('content-type', '').lower() for t in ('text/html', 'application/xhtml+xml')):
                raise PageError('unsupported', '链接未返回 HTML 商品页面')
            return page
        raise PageError('unavailable', '页面跳转次数过多')


class ProductHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta = {}
        self.scripts = []
        self._script = None
        self.title = ''
        self.in_title = False
        self.visible = []
        self._hidden = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'title':
            self.in_title = True
        if tag in {'script', 'style'}:
            self._hidden += 1
        if tag == 'script' and attrs.get('type', '').lower() == 'application/ld+json':
            self._script = []
        if tag == 'meta':
            key = attrs.get('property') or attrs.get('name') or attrs.get('itemprop')
            if key:
                self.meta.setdefault(key.lower(), []).append(attrs.get('content', ''))

    def handle_endtag(self, tag):
        if tag == 'title':
            self.in_title = False
        if tag == 'script' and self._script is not None:
            self.scripts.append(''.join(self._script))
            self._script = None
        if tag in {'script', 'style'}:
            self._hidden = max(0, self._hidden - 1)

    def handle_data(self, value):
        if self._script is not None:
            self._script.append(value)
        if self.in_title:
            self.title += value
        if not self._hidden:
            self.visible.append(value)


def _kind(node, kind):
    types = node.get('@type', [])
    return kind in (types if isinstance(types, list) else [types])


def _products(node, depth=0):
    if depth > 12:
        return
    if isinstance(node, list):
        for part in node[:100]:
            yield from _products(part, depth + 1)
    elif isinstance(node, dict):
        if _kind(node, 'Product'):
            yield node
        else:
            # Do not interpret recommendations or arbitrary script state as the main product.
            for key in ('@graph', 'mainEntity'):
                yield from _products(node.get(key), depth + 1)


def extract_price(html, url):
    parser = ProductHTML()
    parser.feed(html)
    title = parser.title.strip()[:300]
    visible = ' '.join(parser.visible)
    if re.search(r'captcha|人机验证|滑动.{0,8}验证|访问过于频繁|安全验证|verify you are human', title + visible[:5000], re.I):
        raise PageError('restricted', '页面要求安全验证，未采集价格')
    if re.search(r'登录|sign in|log in', title, re.I):
        raise PageError('login_required', '页面要求登录，未采集价格')
    products = []
    for text in parser.scripts[:30]:
        try:
            products.extend(_products(json.loads(text)))
        except (ValueError, RecursionError):
            continue
    if len(products) > 1:
        raise PageError('ambiguous', '页面包含多个商品，无法确认目标商品价格')
    candidates = []
    method = 'json_ld'
    if products:
        product = products[0]
        title = str(product.get('name') or title)[:300]
        offers = product.get('offers', [])
        offers = offers if isinstance(offers, list) else [offers]
        for offer in offers[:100]:
            if not isinstance(offer, dict):
                continue
            currency = str(offer.get('priceCurrency', '')).upper()
            if not re.fullmatch(r'[A-Z]{3}', currency):
                continue
            try:
                if _kind(offer, 'AggregateOffer'):
                    low, high = money(offer.get('lowPrice')), money(offer.get('highPrice'))
                    if low is not None and high is not None:
                        candidates.append((low, high, currency, 'range'))
                elif offer.get('price') is not None:
                    value = money(offer['price'])
                    if value is not None:
                        candidates.append((value, value, currency, 'public_offer'))
            except CommerceError:
                continue
    if not candidates:
        method = 'product_meta'
        values = parser.meta.get('product:price:amount', [])
        currencies = parser.meta.get('product:price:currency', [])
        if len(set(values)) == 1 and len(set(currencies)) == 1 and re.fullmatch(r'[A-Z]{3}', currencies[0].upper()):
            value = money(values[0])
            if value is not None:
                candidates.append((value, value, currencies[0].upper(), 'public_offer'))
    if not candidates and (urlsplit(url).hostname or '') == 'books.toscrape.com':
        # Dedicated, public scraping exercise site. This is clearly labelled in the UI.
        method = 'practice_site'
        match = re.search(r'<p[^>]+class=["\']price_color["\'][^>]*>\s*£([\d.]+)', html)
        if match and 'product_main' in html:
            value = money(match.group(1))
            candidates.append((value, value, 'GBP', 'practice'))
    if not candidates:
        raise PageError('not_found', '公开 HTML 未提供可核对的商品价格；可能需登录或动态加载，可人工记录')
    from decimal import Decimal
    currencies = {c[2] for c in candidates}
    if len(currencies) != 1 or any(Decimal(c[0]) > Decimal(c[1]) for c in candidates):
        raise PageError('ambiguous', '价格币种或区间冲突，需人工核对')
    low = min((c[0] for c in candidates), key=Decimal)
    high = max((c[1] for c in candidates), key=Decimal)
    is_range = low != high or len(candidates) > 1 or any(c[3] == 'range' for c in candidates)
    return {'status': 'range' if is_range else 'ok', 'title': title,
            'price': None if is_range else low, 'low_price': low, 'high_price': high,
            'currency': candidates[0][2], 'price_type': 'range' if is_range else candidates[0][3],
            'note': '公开练习网站价格，非真实竞品' if method == 'practice_site' else '公开展示价格；未计算优惠券、会员条件、运费和结算价，需核对规格',
            'evidence': {'method': method, 'offer_count': len(candidates),
                         'excerpt': f'{title} | {candidates[0][2]} {low}–{high}'[:500]}}


def collect_price(url, reader=None):
    try:
        page = (reader or PublicReader()).read(url)
        result = extract_price(decode_page(page), page.url)
        result['source_url'] = page.url
        result['evidence'].update(html_sha256=hashlib.sha256(page.body).hexdigest(), http_status=page.status)
        return result
    except PageError as exc:
        return {'status': exc.status, 'source_url': url, 'note': str(exc), 'evidence': {}}
    except CommerceError:
        return {'status': 'invalid_data', 'source_url': url, 'note': '链接或价格字段无效，未采集价格', 'evidence': {}}
    except Exception:
        return {'status': 'error', 'source_url': url, 'note': '页面解析失败，未采集价格', 'evidence': {}}
