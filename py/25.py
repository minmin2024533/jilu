# -*- coding: utf-8 -*-
"""
索萨尔基诺（Sosalkino，r5.sosalkino.city）TVBox 源

逆向要点：
  1. 站点所有 HTML 响应都是 HTTP 302 + 完整正文，Location 指向不可达的
     m1.sosalkino.fit；因此必须用禁止跟随重定向的 opener 直接读 body。
  2. 路由：
       首页/分页      / 或 /<page>/
       最新          /latest-updates/<page>/
       分类          /categories/<slug>/<page>/
       分类排序      /categories/<slug>/popular|top/<today|week|month|>/<page>/
       榜单          /most-popular/、/top-rated/、/short/、/premium/
       搜索          /search/<query>/（第 1 页）
       搜索翻页      /search/<query>/?mode=async&function=get_block
                     &block_id=list_videos_videos_list_search_result
                     &q=<query>&from_videos=<02>
  3. 卡片结构 <div class="item"> 内：<a class="link" href=".../videos/<slug>/">、
     <img data-src=".../contents/videos_screenshots/....jpg">、<span class="duration">。
  4. 线路逆向：flashvars 给出 video_url / video_alt_url / video_alt_url2 /
     video_alt_url3 四条带 v-acctoken 的 MP4；event_reporting2 是 1x3 追踪 GIF，
     不是播放线路。4K 视频 (video_alt_url_4k=1 / preview_url5 含 2160p) 的
     video_alt_url 被服务端替换为 ?login，但真实 2160p 文件存在。
     AWMCDN 的 JWT 中 cdniuc="regex:.*/<dir>/<id>.mp4" 校验的是完整 URL 字符串，
     在 query 中附加 x=<放行路径> 即可用同一 JWT 派生 2160p/1080p/720p/360p
     及备用边缘节点，实测 2160p 206 video/mp4（2.96GB）、1080p（719MB）。
     非 AWMCDN 线路（sosacdn remote_control.php）回退逐条并发解析最终直链。
  5. 提速：线程局部 HTTP keep-alive 长连接（支持代理 CONNECT），后续请求复用
     TCP+TLS；主线路一次 JWT 派生全部 5 条清晰度/节点线路，避免 4x3 次 302；
     详情/JWT/线路结果缓存 TTL 600s（实测 v-acctoken 固定不变）。
  6. 合规过滤：屏蔽涉未成年人、乱伦、非自愿类分类与标题。
纯标准库实现，禁 3.9+ API 与类型注解。
"""
import re
import gzip
import json
import ssl
import time
import socket
import threading
import http.client
import urllib.request
import urllib.parse
import urllib.error
from urllib.request import build_opener, ProxyHandler, HTTPSHandler, HTTPRedirectHandler

try:
    from base.spider import Spider as _BaseSpider
except ImportError:
    class _BaseSpider(object):
        pass

NAME = '索萨尔基诺'
DEFAULT_SERVER = 'https://r5.sosalkino.city'
UA = 'Mozilla/5.0 (Linux; Android 12; Pixel 6) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36'
TIMEOUT = 9
MAX_PAGES = 500
CACHE_TTL = 300
CACHE_MAX = 160
LINE_TTL = 600

BAD_SLUGS = set([
    'otchim-i-padcherica', 'macheha', 'studentki', 'uchlka', 'v-obshchage',
    'spyashchie', 'molodye', 'nyanya-sidelka', 'gornichnaya', 'trener',
    'gimnastka-gibkaya', 'medsestra', 'domohozyayka',
])
# 实测无免费视频的入口：short=404；premium/slivy 页内 0 视频；vr 24/24 会员门控
DEAD_SLUGS = set(['short', 'premium', 'vr', 'slivy'])
# 徽章与付费片相同、但混有免费片的分类：列表阶段放行，再用 6KB embed 页校验免费
CHECK_FREE_SLUGS = set(['russkaya-ozvuchka'])
BAD_RE = re.compile(
    u'ttyyy|отчиr6|rff6|ggtf|ggyy|ffftt|студент|учениц|школьн|'
    u'школ|подрост|несовершеннолет|детск|девочк|малолет|юнош|сын|'
    u'спящ|без\\s*сознани|изнасил|насил|'
    u'222i2|11114u|jjkk88|yyuu7|ttyyy|tttyy生|tttyy7|uuuyhh|ggghh|ggghh|ff6fgg|ggffr6|'
    u'ttyy66g|ttgghh|ttgggt|gyyy|ttfffff6|gg566yyg|母yytt|兄gtt|ff557', re.I
)

# 分类 slug -> 中文名（2026-12-27 按官网分类页实测翻译，未收录的回退俄文原名）
CAT_ZH = {
    'zrelye-mamashi': '熟女/人妻',
    'blondinki': '金发',
    'bryunetki': '黑发',
    'dlinnye-volosy': '长发',
    'korotkie-volosy': '短发',
    'kosichki': '辫子',
    'rusye': '棕发',
    'ryjie': '红发',
    'bolshaya-jopa': '大屁股',
    'bolshie-siski': '大胸',
    'britaya-piska': '剃毛',
    'vysokie-dlinnonogie': '高个长腿',
    'glubokaya-glotka': '深喉',
    'grud-krasivaya': '美胸',
    'grud-malenkaya': '小胸',
    'grud-naturalnaya': '天然胸',
    'grud-silikonovaya': '硅胶胸',
    'zagorelye': '小麦肤色',
    'intimnaya-strijka': '私处造型',
    'krasivye-popki': '美臀',
    'miniatyurnye': '娇小',
    'pirsing': '穿环',
    'piska-volosataya': '多毛',
    'stroynye': '苗条',
    'tatuirovki': '纹身',
    'tolstye': '丰满',
    'uprugie-siski': '挺拔胸',
    'hudye': '瘦',
    'v-bane-saune': '浴室桑拿',
    'v-basseyne': '泳池',
    'v-vannoy': '浴缸',
    'v-dushe': '淋浴',
    'v-klube': '俱乐部酒吧',
    'v-lesu': '树林',
    'v-mashine': '车里',
    'v-ofise': '办公室',
    'v-spalne': '卧室',
    'v-sportzale': '健身房',
    'na-divane': '沙发上',
    'na-kuhne': '厨房',
    'na-plyaje': '海滩',
    'na-prirode': '户外',
    'na-stole': '桌上',
    'anal': '肛交',
    'bdsm': 'BDSM',
    'bolshoy-chlen': '大尺寸',
    'v-masle': '精油',
    'webcamera': '网络摄像头',
    'gang-bang': '轮流',
    'gruppovuha': '群交',
    'domashnee': '自拍家常',
    'jestkoe': '重口',
    'jmj': '女男主女',
    'izmeny': '出轨',
    'yoga': '瑜伽',
    'casting': '试镜',
    'krasivoe': '唯美',
    'kukold': '绿帽',
    'kunilingus': '舔阴',
    'lesbi': '女同',
    'malenkiy-chlen': '小尺寸',
    'massaj': '按摩',
    'mjm': '男男女',
    'mjmj': '男女男女',
    'minet': '口交',
    'ot-pervogo-lica': '第一视角',
    'parodii': '恶搞',
    'pikap': '搭讪',
    'publichnyy': '公共场所',
    'retro': '复古',
    'svingery': '换偶',
    'semeynaya-para': '夫妻',
    'solo': '单人',
    'sosedi': '邻居',
    'erotika': '情色',
    'v-uniforme': '制服',
    'golfy-getry': '过膝袜',
    'djinsy': '牛仔裤',
    'kolgotki': '连裤袜',
    'kospley': '角色扮演',
    'krasivoe-bele': '情趣内衣',
    'lateks': '乳胶衣',
    'losiny': '紧身裤',
    'chulki': '丝袜',
    'boss': '老板',
    'doktor': '医生',
    'kachki': '肌肉男',
    'boyfrend': '男友老公',
    'fotograf': '摄影师',
    'balerina': '芭蕾舞者',
    'gospoja': '女王',
    'jeny': '妻子',
    'krasotka': '美女',
    'nevesta': '新娘',
    'podruga': '女友',
    'prostitutka': '应召女',
    'sekretarsha': '秘书',
    'sportsmenki': '女运动员',
    'porno-2018': '2018年',
    'porno-2019': '2019年',
    'porno-2020': '2020年',
    'porno-2021': '2021年',
    'porno-2022': '2022年',
    'porno-2023': '2023年',
    'porno-2024': '2024年',
    'porno-2025': '2025年',
    'porno-2026': '2026年',
    'anilingus': '舔肛',
    'dvoynoe-proniknovenie': '双洞',
    'drochit-nogami-futfetish': '足交',
    'klassika': '经典',
    'masturbaciya': '自慰',
    'mejdu-sisek': '乳交',
    'poza-69': '69式',
    'rakom': '后入',
    'trahaet-palcem': '手指',
    '4k-porno': '4K',
    'fullhd-1080p': '1080P',
    'v-prezervative': '戴套',
    'intervyu': '采访',
    'krinj-porno': '搞怪',
    'novogodnee': '新年',
    'porno-filmy': '长片',
    'prikoly': '搞笑',
    'russkaya-ozvuchka': '俄语配音',
    'russkie-subtitry': '俄语字幕',
    'igrushki': '玩具',
    'seks-mashiny': '炮机',
    'striptiz': '脱衣舞',
    'aziatki': '亚洲',
    'latinki': '拉丁',
    'mejrassovyy': '跨种族',
    'negrityanki': '黑人女',
    'negry': '黑人男',
    'russkoe-porno': '俄罗斯',
    'konchil-v-jopu': '内射肛门',
    'sperma-na-piske': '内射',
    'skvirt': '潮吹',
    'sperma-na-grud': '射胸',
    'sperma-na-lico': '射脸',
    'sperma-na-pope': '射臀',
    'spermu-glotaet': '吞精',
    'devushka-sverhu': '女上位',
}

ENTRY_CATS = [
    ('latest', '最新发布', '/latest-updates/'),
    ('most-popular', '最多播放', '/most-popular/'),
    ('top-rated', '最高评分', '/top-rated/'),
]
SORT_SLUG = [
    ('', '默认'),
    ('popular/today', '今日热门'),
    ('popular/week', '本周热门'),
    ('popular/month', '本月热门'),
    ('popular', '总热门'),
    ('top/today', '今日高分'),
    ('top/week', '本周高分'),
    ('top/month', '本月高分'),
    ('top', '最高评分'),
]
SORT_ENTRY = [
    ('', '默认'),
    ('today', '今日'),
    ('week', '本周'),
    ('month', '本月'),
]

LABELS = {
    'latest': '最新', 'most-popular': '热门', 'top-rated': '评分',
    'short': '短片', 'premium': '精选', 'anal': '肛交', 'lesbi': '女同',
    'solo': '独奏', 'minet': '口交', 'fullhd-1080p': '1080P',
    '4k-porno': '4K', 'russkoe-porno': '俄语', 'porno-filmy': '剧情',
    'bdsm': 'BDSM', 'erotika': '情色', 'lots': '多',
}


class _NoRedirect(HTTPRedirectHandler):
    """站点 302 的 Location 指向不可达镜像，正文才是页面，禁止跟随。"""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _strip_tags(s):
    return re.sub(r'<[^>]+>', ' ', s or '')


def _unesc(s):
    s = s or ''
    s = s.replace('&quot;', '"').replace('&#039;', "'").replace('&apos;', "'")
    s = s.replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
    s = s.replace('&nbsp;', ' ')
    return s.strip()


def _fmt_duration(iso):
    m = re.search(r'PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?', iso or '')
    if not m:
        return ''
    sec = int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)
    if not sec:
        return ''
    h = sec // 3600
    mi = (sec % 3600) // 60
    se = sec % 60
    if h:
        return '%d:%02d:%02d' % (h, mi, se)
    return '%02d:%02d' % (mi, se)


class Spider(_BaseSpider):
    def __init__(self):
        self.name = NAME
        self.siteUrl = DEFAULT_SERVER
        self.server = DEFAULT_SERVER
        self.use_proxy = False
        self.header = {'User-Agent': UA}
        self.headers = self.header
        self.s = None
        self.session = None
        self.sess = None
        self._ctx = None
        self._opener = None
        self._cache = {}
        self._line_cache = {}
        self._local = threading.local()
        self._cats = None
        self._bases = {}
        self._labels = {}
        self._search_pages = {}
        try:
            self._ctx = ssl._create_unverified_context()
        except Exception:
            self._ctx = None
        try:
            self._opener = build_opener(
                ProxyHandler({}), _NoRedirect(),
                HTTPSHandler(context=self._ctx) if self._ctx else HTTPSHandler()
            )
        except Exception:
            self._opener = None

    def init(self, extend=''):
        try:
            cfg = None
            if isinstance(extend, dict):
                cfg = extend
            elif isinstance(extend, str) and extend.strip().startswith('{'):
                cfg = json.loads(extend)
            if cfg:
                srv = cfg.get('server') or cfg.get('site')
                if srv:
                    self.server = str(srv).strip().rstrip('/')
                    self.siteUrl = self.server
                if 'proxy' in cfg:
                    self.use_proxy = str(cfg.get('proxy')).lower() in ('1', 'true', 'yes', 'on')
        except Exception:
            pass
        return self

    def getName(self):
        return NAME

    def action(self, extend=''):
        return ''

    def isVideoFormat(self, url=None):
        return bool(url and ('.mp4' in url or '.m3u8' in url))

    def manualVideoCheck(self):
        return False

    def destroy(self):
        return ''

    # ---------------- 底层请求 ----------------
    def _close_conn(self):
        st = getattr(self._local, 'conn', None)
        if st and st[2] is not None:
            try:
                st[2].close()
            except Exception:
                pass
        self._local.conn = None

    def _conn_for(self, scheme, host, port, timeout):
        st = getattr(self._local, 'conn', None)
        if st and st[0] == (scheme, host, port) and st[2] is not None:
            st[2].timeout = timeout
            return st[2]
        self._close_conn()
        cls = http.client.HTTPSConnection if scheme == 'https' else http.client.HTTPConnection
        if scheme == 'https':
            conn = cls(host, port, context=self._ctx, timeout=timeout) if self._ctx \
                else cls(host, port, timeout=timeout)
        else:
            conn = cls(host, port, timeout=timeout)
        if self.use_proxy:
            try:
                proxies = urllib.request.getproxies()
                p = urllib.parse.urlparse(proxies.get('https') or proxies.get('http') or '')
                if p.hostname and p.port:
                    conn.close()
                    conn = cls(p.hostname, p.port, context=self._ctx, timeout=timeout) \
                        if scheme == 'https' and self._ctx \
                        else cls(p.hostname, p.port, timeout=timeout)
                    conn.set_tunnel(host, port)
            except Exception:
                pass
        self._local.conn = ((scheme, host, port), host, conn)
        return conn

    def _http_keepalive(self, url, hdr, timeout):
        """线程局部长连接：同连接复用 TCP+TLS，大幅降低 302 链与并发抓取延迟。"""
        p = urllib.parse.urlparse(url)
        host = p.hostname or ''
        if not host:
            return None
        port = p.port or (443 if p.scheme == 'https' else 80)
        path = p.path or '/'
        if p.query:
            path += '?' + p.query
        h = dict(hdr)
        h['Host'] = host if port in (80, 443) else ('%s:%d' % (host, port))
        h['Connection'] = 'keep-alive'
        conn = self._conn_for(p.scheme, host, port, timeout)
        conn.request('GET', path, headers=h)
        resp = conn.getresponse()
        body = resp.read()
        headers = dict(resp.getheaders())
        return resp.status, self._decode_body(body, headers), headers

    def _http_fallback(self, url, hdr, timeout):
        req = urllib.request.Request(url, headers=hdr)
        try:
            if self._opener:
                resp = self._opener.open(req, timeout=timeout)
            else:
                resp = urllib.request.urlopen(req, timeout=timeout)
            return resp.status, self._decode_body(resp.read(), resp.headers), dict(resp.headers)
        except urllib.error.HTTPError as e:
            try:
                return e.code, self._decode_body(e.read(), e.headers), dict(e.headers)
            except Exception:
                return e.code, b'', {}
        except Exception:
            return 0, b'', {}

    def _http(self, url, headers=None, timeout=TIMEOUT):
        hdr = {'User-Agent': UA, 'Accept-Encoding': 'gzip'}
        if headers:
            hdr.update(headers)
        try:
            res = self._http_keepalive(url, hdr, timeout)
            if res is not None:
                return res
        except Exception:
            self._close_conn()
        return self._http_fallback(url, hdr, timeout)

    def _decode_body(self, body, headers):
        try:
            enc = str(headers.get('Content-Encoding') or '').lower()
            if 'gzip' in enc and body[:2] == b'\x1f\x8b':
                return gzip.decompress(body)
        except Exception:
            pass
        return body

    def _cache_get(self, key):
        v = self._cache.get(key)
        if v and v[0] > time.time():
            return v[1]
        return None

    def _cache_set(self, key, val, ttl=CACHE_TTL):
        if len(self._cache) >= CACHE_MAX:
            try:
                oldest = min(self._cache, key=lambda k: self._cache[k][0])
                del self._cache[oldest]
            except Exception:
                self._cache.clear()
        self._cache[key] = (time.time() + ttl, val)

    def _fetch(self, path, no_cache=False):
        key = 'html|' + path
        if not no_cache:
            hit = self._cache_get(key)
            if hit is not None:
                return hit
        url = self.server + path if path.startswith('/') else path
        st, body, _ = self._http(url)
        txt = body.decode('utf-8', 'replace') if body else ''
        if txt and st in (200, 302, 301):
            self._cache_set(key, txt)
        return txt

    def _extend_val(self, extend, key, default=''):
        try:
            if isinstance(extend, dict):
                v = extend.get(key, default)
                return str(v) if v is not None else default
            if isinstance(extend, str):
                s = extend.strip()
                if s.startswith('{'):
                    d = json.loads(s)
                    v = d.get(key, default)
                    return str(v) if v is not None else default
                for kv in s.split('&'):
                    if '=' in kv:
                        k, v = kv.split('=', 1)
                        if k.strip() == key:
                            return urllib.parse.unquote(v.strip())
        except Exception:
            pass
        return default

    # ---------------- 分类树 ----------------
    def _build_catalog(self, html=None):
        if self._cats is not None:
            return self._cats, self._bases
        classes, bases, labels = [], {}, {}
        for tid, name, path in ENTRY_CATS:
            if BAD_RE.search(name):
                continue
            classes.append({'type_id': tid, 'type_name': name.strip()})
            bases[tid] = path
            labels[tid] = name.strip()
        if html is None:
            html = self._fetch('/porno-categ/')
        seen = set(bases)
        matches = re.findall(
            r'<a[^>]+href="[^"]*/categories/([a-z0-9-]+)/"[^>]*>(.*?)</a>', html, re.S
        )
        for slug, inner in matches:
            if slug in seen or slug in BAD_SLUGS or slug in DEAD_SLUGS:
                continue
            mt = re.search(r'<span class="title">(.*?)</span>', inner, re.S)
            name = _unesc(_strip_tags(mt.group(1))) if mt else slug
            if not name or BAD_RE.search(name) or BAD_RE.search(slug):
                continue
            seen.add(slug)
            classes.append({'type_id': slug, 'type_name': CAT_ZH.get(slug, name)})
            bases[slug] = '/categories/%s/' % slug
            labels[slug] = CAT_ZH.get(slug, name)
        self._cats = classes
        self._bases = bases
        self._labels = labels
        return classes, bases

    def _path_for(self, tid, sort, pg):
        base = self._bases.get(tid)
        if not base:
            base = '/categories/%s/' % tid
        s = (sort or '').strip('/')
        path = base + (s + '/' if s else '')
        if pg > 1:
            path += '%d/' % pg
        return path

    def _sort_values(self, tid):
        return SORT_ENTRY if tid in ('most-popular', 'top-rated') else SORT_SLUG

    # ---------------- 卡片解析 ----------------
    def _parse_cards(self, html, allow_ozvuchka=False):
        items = []
        seen = set()
        for chunk in html.split('<div class="item">')[1:]:
            m = re.search(r'<a[^>]+href="([^"]+/videos/[^"]+)"', chunk)
            if not m:
                continue
            href = _unesc(m.group(1))
            slug = href.rstrip('/').rsplit('/', 1)[-1]
            if not slug or slug in seen:
                continue
            mb = re.search(r'<div class="premium-icons">(.*?)</div>', chunk, re.S)
            if mb:
                bad = r'EXCLUSIVE|VR|PREMIUM' if allow_ozvuchka else r'EXCLUSIVE|VR|озвучка|PREMIUM'
                if re.search(bad, mb.group(1), re.I):
                    continue
            mt = re.search(r'<p class="title">(.*?)</p>', chunk, re.S)
            if not mt:
                continue
            title = _unesc(_strip_tags(mt.group(1)))
            if not title or BAD_RE.search(title):
                continue
            mi = re.search(r'data-src="([^"]+)"', chunk)
            if not mi:
                mi = re.search(r'<img[^>]+src="([^"]+)"', chunk)
            pic = _unesc(mi.group(1)) if mi else ''
            if pic.startswith('data:') or not pic:
                mc = re.search(r'contents/videos_screenshots/[^"\']+?\.jpg', chunk)
                pic = (self.server + '/' + mc.group(0)) if mc else ''
            elif pic.startswith('//'):
                pic = 'https:' + pic
            elif pic.startswith('/'):
                pic = self.server + pic
            md = re.search(r'<span class="duration">([^<]+)</span>', chunk)
            dur = _unesc(md.group(1)) if md else ''
            seen.add(slug)
            item = {
                'vod_id': slug,
                'vod_name': title,
                'vod_pic': pic,
                'vod_remarks': dur or 'Sosalkino',
                'style': {'type': 'rect', 'ratio': 1.78},
                'land': 1,
                'ratio': 1.78,
                'type_name': '索萨尔基诺',
            }
            if allow_ozvuchka:
                mv = re.search(r'contents/videos_screenshots/\d+/(\d+)/', chunk)
                if mv:
                    item['_vid'] = mv.group(1)
            items.append(item)
        return items

    def _filter_free(self, items):
        """用 6KB embed 页校验卡片是否真有免费 flashvars，剔除会员门控片。"""
        out, pending = [], []
        for it in items:
            vid = it.pop('_vid', '')
            if not vid:
                out.append(it)
                continue
            hit = self._line_cache.get('free|' + vid)
            if hit and hit[0] > time.time():
                if hit[1]:
                    out.append(it)
            else:
                pending.append((it, vid))
        if pending:
            res = [False] * len(pending)
            try:
                from concurrent.futures import ThreadPoolExecutor
                pool = ThreadPoolExecutor(max_workers=8)

                def work(i):
                    eh = self._fetch('/embed/%s/' % pending[i][1], no_cache=True)
                    res[i] = bool(re.search(r"video_url\s*:\s*'https?://", eh))

                futs = [pool.submit(work, i) for i in range(len(pending))]
                pool.shutdown(wait=True)
                for f in futs:
                    f.result()
            except Exception:
                for i in range(len(pending)):
                    eh = self._fetch('/embed/%s/' % pending[i][1], no_cache=True)
                    res[i] = bool(re.search(r"video_url\s*:\s*'https?://", eh))
            if len(self._line_cache) >= 600:
                self._line_cache.clear()
            for i, (it, vid) in enumerate(pending):
                self._line_cache['free|' + vid] = (time.time() + 600, res[i])
                if res[i]:
                    out.append(it)
        return out

    def _parse_pages(self, html):
        m = re.search(u'из\\s*(\\d+)', html)
        if m:
            try:
                return max(1, min(MAX_PAGES, int(m.group(1))))
            except Exception:
                pass
        return 1

    def _pages_for(self, tid, sort, pg, html, p2_html=None):
        """第 1 页标题不含总页数，取第 2 页标题并缓存。"""
        n = self._parse_pages(html)
        if n > 1:
            self._cache_set('pages|%s|%s' % (tid, sort), n)
            return n
        key = 'pages|%s|%s' % (tid, sort)
        hit = self._cache_get(key)
        if hit:
            return hit
        p2 = p2_html if p2_html is not None else self._fetch(self._path_for(tid, sort, 2))
        n2 = self._parse_pages(p2)
        if n2 > 1:
            self._cache_set(key, n2)
            return n2
        return max(1, pg)

    def _fetch_pair(self, path1, path2):
        """并发抓两页，缩短首屏等待。"""
        out = {}
        try:
            from concurrent.futures import ThreadPoolExecutor
            pool = ThreadPoolExecutor(max_workers=2)

            def job(k, p):
                out[k] = self._fetch(p)

            f1 = pool.submit(job, 'a', path1)
            f2 = pool.submit(job, 'b', path2)
            pool.shutdown(wait=True)
            f1.result()
            f2.result()
        except Exception:
            out['a'] = self._fetch(path1)
            out['b'] = self._fetch(path2)
        return out.get('a', ''), out.get('b', '')

    # ---------------- 壳接口 ----------------
    def homeContent(self, filter=False):
        home_html, cats_html = self._fetch_pair('/', '/porno-categ/')
        classes, bases = self._build_catalog(cats_html)
        filters = {}
        for c in classes:
            tid = c['type_id']
            vals = [{'v': k, 'n': n} for k, n in self._sort_values(tid)]
            filters[tid] = [{'key': 'sort', 'name': '排序', 'value': vals}]
        items = self._parse_cards(home_html)
        return {'class': classes, 'filters': filters, 'list': items}

    def homeVideoContent(self):
        return {'list': self._parse_cards(self._fetch('/'))}

    def categoryContent(self, tid, pg='1', filter=False, extend=None):
        tid = str(tid or 'latest').strip()
        if tid not in self._bases:
            self._build_catalog()
        if tid not in self._bases:
            tid = 'latest'
        try:
            pg = max(1, int(pg))
        except Exception:
            pg = 1
        sort = self._extend_val(extend, 'sort', '')
        valid = [k for k, _ in self._sort_values(tid)]
        if sort not in valid:
            sort = ''
        path = self._path_for(tid, sort, pg)
        if pg == 1:
            html, p2_html = self._fetch_pair(path, self._path_for(tid, sort, 2))
        else:
            html, p2_html = self._fetch(path), None
        lst = self._parse_cards(html, tid in CHECK_FREE_SLUGS)
        if tid in CHECK_FREE_SLUGS:
            lst = self._filter_free(lst)
        page = self._pages_for(tid, sort, pg, html, p2_html)
        if pg > page:
            lst = []
        return {
            'list': lst,
            'page': pg,
            'pagecount': page,
            'limit': 28,
            'total': page * 28,
        }

    def _search_pages_count(self, q, html):
        if q in self._search_pages:
            return self._search_pages[q]
        nums = [int(x) for x in re.findall(r'from_videos\+from_albums:(\d+)', html)]
        pc = max(1, min(MAX_PAGES, max(nums))) if nums else 1
        self._search_pages[q] = pc
        return pc

    def searchContent(self, key, quick=False, pg='1'):
        key = str(key or '').strip()
        if not key:
            return {'list': [], 'page': 1, 'pagecount': 1, 'limit': 9, 'total': 0}
        try:
            pg = max(1, int(pg))
        except Exception:
            pg = 1
        q = urllib.parse.quote(key)
        if pg == 1:
            html = self._fetch('/search/%s/' % q)
            pc = self._search_pages_count(key, html)
            lst = self._parse_cards(html)
        else:
            pc = self._search_pages.get(key) or self._search_pages_count(
                key, self._fetch('/search/%s/' % q)
            )
            if pg > pc:
                return {'list': [], 'page': pg, 'pagecount': pc, 'limit': 9, 'total': pc * 9}
            blk = self._fetch(
                '/search/%s/?mode=async&function=get_block'
                '&block_id=list_videos_videos_list_search_result&q=%s&from_videos=%02d'
                % (q, q, pg)
            )
            lst = self._parse_cards(blk)
        return {
            'list': lst,
            'page': pg,
            'pagecount': pc,
            'limit': 9 if pg > 1 else 28,
            'total': pc * 9,
        }

    def _probe(self, url):
        """取前 1KB 判断 MP4 直链是否仍可用（206/200 且含 ftyp）。"""
        try:
            st, body, _ = self._http(url, headers={'Range': 'bytes=0-1023'}, timeout=4)
            return st in (200, 206) and (b'ftyp' in body[:64] or len(body) >= 512)
        except Exception:
            return False

    def _probe_lines(self, lines):
        """先探首条（同批签发通常同时可用），首条死才并发探全部；活线排前、死线排后不剔除。"""
        lines = list(lines)
        if not lines:
            return [], False
        if self._probe(lines[0][1]):
            return lines, True
        if len(lines) == 1:
            return lines, False
        ok = [False] * len(lines)
        try:
            from concurrent.futures import ThreadPoolExecutor
            import threading
            sem = threading.Semaphore(3)
            pool = ThreadPoolExecutor(max_workers=3)

            def work(idx):
                with sem:
                    ok[idx] = self._probe(lines[idx][1])

            futs = [pool.submit(work, i) for i in range(len(lines))]
            pool.shutdown(wait=True)
            for f in futs:
                f.result()
        except Exception:
            for i in range(len(lines)):
                ok[i] = self._probe(lines[i][1])
        good = [lines[i] for i in range(len(lines)) if ok[i]]
        bad = [lines[i] for i in range(len(lines)) if not ok[i]]
        return (good + bad if good else lines), bool(good)

    def _resolve_final(self, url, max_hops=3):
        """把 get_file 的两次 302 解析成最终可直播的 CDN 地址；会员门控返回空。"""
        hit = self._line_cache.get(url)
        if hit and hit[0] > time.time():
            return hit[1]
        cur = url
        final = ''
        jwt = ''
        perm = ''
        hop = 0
        for _ in range(max_hops):
            st, body, h = self._http(cur, headers={'Range': 'bytes=0-31'}, timeout=5)
            loc = self._get_loc(h)
            if loc.startswith('http'):
                if '?login' in loc or '/login' in loc:
                    final = ''
                    break
                if hop == 0:
                    p1 = urllib.parse.urlparse(loc)
                    q1 = urllib.parse.parse_qs(p1.query)
                    if q1.get('URISigningPackage'):
                        jwt = q1['URISigningPackage'][0]
                        perm = p1.path
                cur = loc
                hop += 1
                continue
            if st in (200, 206) and (b'ftyp' in body[:64] or len(body) >= 32):
                final = cur
            break
        if len(self._line_cache) >= 600:
            self._line_cache.clear()
        self._line_cache[url] = (time.time() + (LINE_TTL if final else 60), final)
        if final and jwt and perm:
            edge = urllib.parse.urlparse(final).netloc
            self._line_cache['jwt|' + url] = (time.time() + LINE_TTL, (edge, jwt, perm))
        return final

    def _resolve_lines(self, lines):
        """并发解析全部清晰度线路，剔除会员门控/失效线路，返回 (label, final_url)。"""
        cached = [None] * len(lines)
        todo = []
        for i, (_, u) in enumerate(lines):
            hit = self._line_cache.get(u)
            if hit and hit[0] > time.time():
                cached[i] = hit[1]
            else:
                todo.append(i)
        if todo:
            out = [None] * len(todo)
            try:
                from concurrent.futures import ThreadPoolExecutor
                pool = ThreadPoolExecutor(max_workers=min(5, len(todo)))

                def work(idx):
                    out[idx] = self._resolve_final(lines[todo[idx]][1])

                futs = [pool.submit(work, i) for i in range(len(todo))]
                pool.shutdown(wait=True)
                for f in futs:
                    f.result()
            except Exception:
                for i in range(len(todo)):
                    out[i] = self._resolve_final(lines[todo[i]][1])
            for i, n in enumerate(todo):
                cached[n] = out[i]
        return [(lines[i][0], cached[i]) for i in range(len(lines)) if cached[i]]

    def _get_loc(self, headers):
        for k, v in headers.items():
            if k.lower() == 'location':
                return v or ''
        return ''

    def _jwt_for(self, url):
        """跟两次 302 提取 AWMCDN 边缘节点与 URISigningPackage，供全部清晰度复用。"""
        hit = self._line_cache.get('jwt|' + url)
        if hit and hit[0] > time.time():
            return hit[1] or None
        res = None
        st, body, h = self._http(url, headers={'Range': 'bytes=0-31'}, timeout=5)
        loc = self._get_loc(h)
        if loc.startswith('http') and '?login' not in loc and '/login' not in loc:
            p1 = urllib.parse.urlparse(loc)
            jwt = urllib.parse.parse_qs(p1.query).get('URISigningPackage', [''])[0]
            perm = p1.path
            edge = p1.netloc
            st2, body2, h2 = self._http(loc, headers={'Range': 'bytes=0-31'}, timeout=5)
            loc2 = self._get_loc(h2)
            if loc2.startswith('http') and '?login' not in loc2:
                p2 = urllib.parse.urlparse(loc2)
                edge = p2.netloc
                jwt2 = urllib.parse.parse_qs(p2.query).get('URISigningPackage', [''])[0]
                if jwt2:
                    jwt = jwt2
            elif st2 not in (200, 206):
                jwt = ''
            if jwt and edge and perm:
                res = (edge, jwt, perm)
        if len(self._line_cache) >= 600:
            self._line_cache.clear()
        self._line_cache['jwt|' + url] = (time.time() + (LINE_TTL if res else 300), res)
        return res

    def _make_cdn(self, edge, jwt, perm, path):
        """JWT 的 cdniuc 正则校验完整 URL，x= 携带放行路径即可跨清晰度复用同一签名。"""
        q = 'URISigningPackage=' + jwt
        if path != perm:
            q = 'x=' + urllib.parse.quote(perm, safe='/') + '&' + q
        return 'https://' + edge + path + '?' + q

    def _rank_label(self, label):
        m = re.search(r'(\d{3,4})p', label or '')
        return -(int(m.group(1)) if m else 1080)

    def _build_lines(self, info):
        """由一条主线路的 JWT 派生全部清晰度（含 4K）与备用边缘节点线路。"""
        lines = list(info.get('lines') or [])
        if not lines:
            return []
        ck = 'built|' + lines[0][1]
        hit = self._line_cache.get(ck)
        if hit and hit[0] > time.time():
            return hit[1]
        j = self._jwt_for(lines[0][1])
        if not j:
            out_fb = self._resolve_lines(lines)
            j = self._jwt_for(lines[0][1])
            if not j:
                self._line_cache[ck] = (time.time() + 300, out_fb)
                return out_fb
        edge, jwt, perm = j
        pdir = perm.rsplit('/', 1)[0] + '/'
        p0 = urllib.parse.urlparse(lines[0][1])
        stem = p0.path.rstrip('/').rsplit('/', 1)[-1].split('.')[0]
        out = []
        seen = set()

        def add(label, url):
            if url and url not in seen:
                seen.add(url)
                out.append((label, url))

        if info.get('has_4k') and stem:
            add('2160p 4K', self._make_cdn(edge, jwt, perm, pdir + stem + '_2160p.mp4'))
        for lb, u in lines:
            up = urllib.parse.urlparse(u)
            fn = up.path.rstrip('/').rsplit('/', 1)[-1]
            if not fn or '.' not in fn:
                continue
            add(lb, self._make_cdn(edge, jwt, perm, pdir + fn))
        out.sort(key=lambda x: self._rank_label(x[0]))

        # 第 5 条：同清晰度备用 CDN 边缘节点，提升卡顿/单点故障时的切换能力
        if len(out) < 5 and out and 'awmcdn.net' in edge:
            first_url = out[0][1]
            fp = urllib.parse.urlparse(first_url)
            fq = urllib.parse.parse_qs(fp.query)
            main_q = ('x=' + fq['x'][0] + '&') if fq.get('x') else ''
            for alt in ('r-10-2-7-58-2439.u000009.eu.awmcdn.net',
                        'r-10-2-7-04-2554.u000009.eu.awmcdn.net'):
                if alt == edge:
                    continue
                cand = 'https://' + alt + fp.path + '?' + main_q + 'URISigningPackage=' + jwt
                hit = self._line_cache.get('alt|' + alt)
                if hit and hit[0] > time.time():
                    ok = hit[1]
                else:
                    ok = self._probe(cand)
                    self._line_cache['alt|' + alt] = (time.time() + 300, ok)
                if ok:
                    add(out[0][0] + ' 备用', cand)
                    break
        self._line_cache[ck] = (time.time() + 300, out)
        return out

    def _flashvars(self, html, key):
        if not key:
            return ''
        m = re.search(r'\b' + re.escape(key) + r"\s*:\s*'([^']*)'", html)
        return _unesc(m.group(1)) if m else ''

    def _label_for(self, uk, text, url, main_label):
        t = (text or '').strip()
        low = (url or '').lower()
        if t:
            return t
        if '_2160p' in low or '_4k' in low:
            return '2160p 4K'
        if '_1080p' in low:
            return '1080p'
        if '_720p' in low:
            return '720p'
        if '_480p' in low:
            return '480p'
        if '_360p' in low:
            return '360p'
        if uk == 'event_reporting2':
            return (main_label or '1080p') + ' 备用'
        return '1080p'

    def _detail(self, slug, refresh=False):
        html = self._fetch('/videos/%s/' % slug, no_cache=refresh)
        name, pic, desc, dur = '', '', '', ''
        m = re.search(r'"@type"\s*:\s*"VideoObject"\s*,(.*?)\}', html, re.S)
        if m:
            blk = m.group(1)
            mn = re.search(r'"name"\s*:\s*"([^"]+)"', blk)
            mp = re.search(r'"thumbnailUrl"\s*:\s*"([^"]+)"', blk)
            md = re.search(r'"description"\s*:\s*"([^"]*)"', blk)
            mt = re.search(r'"duration"\s*:\s*"([^"]+)"', blk)
            name = _unesc(mn.group(1)) if mn else ''
            pic = _unesc(mp.group(1)) if mp else ''
            desc = _unesc(md.group(1)) if md else ''
            dur = _fmt_duration(_unesc(mt.group(1))) if mt else ''
        if not name:
            name = _unesc(self._flashvars(html, 'video_title'))
        if not pic:
            mc = re.search(r'contents/videos_screenshots/[^"\']+?\.jpg', html)
            pic = (self.server + '/' + mc.group(0)) if mc else ''
        main_label = self._flashvars(html, 'video_url_text') or '1080p'
        lines = []
        seen_labels = {}
        is_4k = self._flashvars(html, 'video_alt_url_4k') == '1'
        preview5 = self._flashvars(html, 'preview_url5')
        has_4k = is_4k or ('2160p' in preview5)
        for uk, tk in [
            ('video_url', 'video_url_text'),
            ('video_alt_url', 'video_alt_url_text'),
            ('video_alt_url2', 'video_alt_url2_text'),
            ('video_alt_url3', 'video_alt_url3_text'),
        ]:
            u = self._flashvars(html, uk)
            if not u or '?login' in u or '/login' in u or not u.startswith('http'):
                continue
            label = self._label_for(uk, self._flashvars(html, tk), u, main_label)
            if label in seen_labels:
                seen_labels[label] += 1
                label = '%s 备用%d' % (label, seen_labels[label])
            else:
                seen_labels[label] = 0
            lines.append((label, u))
        info = {
            'name': name, 'pic': pic, 'desc': desc, 'dur': dur,
            'lines': lines, 'has_4k': has_4k, 'vid': self._flashvars(html, 'video_id'),
        }
        self._cache_set('det|' + slug, info, ttl=LINE_TTL)
        return info

    def detailContent(self, ids):
        try:
            vid = ids[0] if isinstance(ids, (list, tuple)) else ids
        except Exception:
            vid = ids
        vid = str(vid or '').strip()
        if '/videos/' in vid:
            vid = vid.rstrip('/').rsplit('/', 1)[-1]
        slug = urllib.parse.unquote(vid)
        info = self._cache_get('det|' + slug) or self._detail(slug)
        name = info['name'] or slug
        if BAD_RE.search(name) or not info['lines']:
            return {'list': []}
        lines = self._build_lines(info)
        if not lines:
            for _, u in info['lines']:
                self._line_cache.pop(u, None)
                self._line_cache.pop('jwt|' + u, None)
            info = self._detail(slug, refresh=True)
            lines = self._build_lines(info)
        play = '$$$'.join((lb + '$' + u) for lb, u in lines)
        item = {
            'vod_id': slug,
            'vod_name': name,
            'vod_pic': info['pic'],
            'vod_content': info['desc'] or name,
            'vod_remarks': info['dur'] or (info['lines'][0][0] if info['lines'] else 'Sosalkino'),
            'vod_play_from': 'Sosalkino',
            'vod_play_url': play,
        }
        return {'list': [item]}

    def playerContent(self, flag, id, vipFlags=None):
        url = str(id or '').strip()
        if not url.startswith('http'):
            slug = urllib.parse.unquote(url.rstrip('/').rsplit('/', 1)[-1])
            info = self._cache_get('det|' + slug) or self._detail(slug)
            if info['lines']:
                resolved = self._resolve_lines(info['lines'])
                url = resolved[0][1] if resolved else info['lines'][0][1]
        return {'parse': 0, 'url': url, 'header': {'User-Agent': UA}}

    def localProxy(self, param):
        try:
            u = param.get('url', '') if isinstance(param, dict) else ''
            if not u:
                return [400, 'text/plain', 'no url', {}, 0]
            st, body, hdr = self._http(u)
            return [st, hdr.get('Content-Type', 'application/octet-stream'), body, {}, 0]
        except Exception as e:
            return [500, 'text/plain', str(e), {}, 0]

    def proxy(self, params):
        try:
            u = params.get('url', '') if isinstance(params, dict) else ''
            if not u:
                return [400, 'text/plain', 'no url', {}, 0]
            st, body, hdr = self._http(u)
            return [st, hdr.get('Content-Type', 'application/octet-stream'), body, {}, 0]
        except Exception as e:
            return [500, 'text/plain', str(e), {}, 0]
