# -*- coding: utf-8 -*-
# 套路回放 · 玩物社区直播回顾点播爬虫（TVBox/影视仓 Spider）
import re, json
from urllib.parse import quote
try:
    import requests as _requests
except Exception:
    _requests = None
import urllib.request


class Spider:
    def __init__(self):
        self.name = "套路回放"
        self.mirrors = [
            "https://answer.vqcdgpta.cc",
            "https://wikipedia.wg85t97p.cc",
            "https://ekskxauthor.obifwihr.cc",
            "https://wanwushequ.io",
        ]
        self.site = self.mirrors[0]
        self.header = {
            "User-Agent": "Mozilla/5.0 (Linux; Android 13; SM-S9080) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36",
            "Accept-Language": "zh-CN,zh;q=0.9",
        }
        self.s = _requests.Session() if _requests else None
        self.cats = [
            ("zhibo-huifang", "直播回顾"),
            ("zhibo-huifang?order=hot", "热门回放"),
            ("search:套路直播", "套路直播"),
            ("search:玩物直播", "玩物直播"),
            ("search:女王调教", "女王调教"),
        ]
        self._bad = re.compile(r"(棋牌|约炮|博彩|赌场|充值|代理|加盟|联系方式|微信|telegram|t\.me|广告|推广)", re.I)

    def getDependence(self):
        return []

    def manualVideoCheck(self):
        return False

    def isVideoFormat(self, url):
        u = str(url or "").lower()
        return u.endswith((".m3u8", ".mp4", ".flv", ".mkv")) or "m3u8" in u

    def destroy(self):
        pass

    def action(self, action):
        return {}

    def init(self, extend=""):
        pass

    def _get(self, path):
        last = ""
        for base in self.mirrors:
            url = base + path
            try:
                if self.s:
                    r = self.s.get(url, headers={**self.header, "Referer": base + "/"}, timeout=20)
                    if r.status_code == 200 and len(r.text) > 1000:
                        self.site = base
                        return r.text
                else:
                    req = urllib.request.Request(url, headers={**self.header, "Referer": base + "/"})
                    with urllib.request.urlopen(req, timeout=20) as resp:
                        text = resp.read().decode("utf-8", "ignore")
                    if len(text) > 1000:
                        self.site = base
                        return text
            except Exception as e:
                last = str(e)
        return ""

    def _items(self, html):
        if not html:
            return []
        out = []
        seen = set()
        for m in re.finditer(r'"name":\s*"([^"]+)"[\s\S]{0,600}?"embedUrl":\s*"[^"]*id=(\d+)"', html):
            title, vid = m.group(1).strip(), m.group(2)
            if vid in seen or self._bad.search(title):
                continue
            seen.add(vid)
            out.append({"vod_id": vid, "vod_name": title, "vod_pic": "", "vod_remarks": "直播回放"})
        if out:
            pics = re.findall(r'"thumbnailUrl":\s*\[\s*"(https://[^"]+)"', html)
            for i, it in enumerate(out):
                if i < len(pics):
                    it["vod_pic"] = pics[i]
            return out
        # 搜索页无结构化数据：用详情路径作 id，播放时再解析数字 id
        for m in re.finditer(r'href="(/videos/[^"/]+/vd-[^"/]+/)"[^>]*>([\s\S]{0,300}?)</a>', html):
            path = m.group(1)
            if path in seen:
                continue
            title = " ".join(re.sub(r"<[^>]+>", " ", m.group(2)).split())
            if len(title) < 4 or self._bad.search(title):
                continue
            seen.add(path)
            out.append({"vod_id": path, "vod_name": title[:60], "vod_pic": "", "vod_remarks": "直播回放"})
        return out

    def homeContent(self, filter=None):
        cats = [{"type_id": slug, "type_name": name} for slug, name in self.cats]
        html = self._get("/videos/zhibo-huifang/")
        return {"class": cats, "filters": {}, "list": self._items(html)}

    def homeVideoContent(self):
        return {"list": self._items(self._get("/videos/zhibo-huifang/"))}

    def categoryContent(self, tid, pg=1, filter=None, extend=None):
        pg = int(pg or 1)
        if str(tid).startswith("search:"):
            items = self._items(self._get("/videos/search/" + quote(str(tid)[7:]) + "/"))
            return {"list": items, "page": pg, "pagecount": 1, "limit": len(items), "total": len(items)}
        if "order=hot" in str(tid):
            path = "/videos/zhibo-huifang/?order=hot" if pg == 1 else "/videos/zhibo-huifang/page/%d/?order=hot" % pg
        else:
            path = "/videos/zhibo-huifang/" if pg == 1 else "/videos/zhibo-huifang/page/%d/" % pg
        items = self._items(self._get(path))
        return {"list": items, "page": pg, "pagecount": 999, "limit": len(items), "total": 16812}

    def detailContent(self, ids):
        vid = str(ids[0] if isinstance(ids, (list, tuple)) else ids)
        return {"list": [{
            "vod_id": vid,
            "vod_name": "套路回放" + vid,
            "vod_pic": "",
            "vod_play_from": "套路回放",
            "vod_play_url": "播放$" + vid,
        }]}

    def searchContent(self, key, quick=False, pg="1"):
        path = "/videos/search/" + quote(str(key)) + "/"
        return {"list": self._items(self._get(path)), "page": 1}

    def playerContent(self, flag, ids, vipFlags=None):
        vid = str(ids)
        if not vid.isdigit():
            html = self._get(vid)
            m = re.search(r"embed\?id=(\d+)", html or "")
            if not m:
                return {"parse": 0, "playUrl": "", "url": ""}
            vid = m.group(1)
        for base in [self.site] + [m for m in self.mirrors if m != self.site]:
            try:
                headers = {**self.header, "Content-Type": "application/json",
                           "X-Requested-With": "XMLHttpRequest",
                           "Referer": base + "/videos/zhibo-huifang/"}
                if self.s:
                    r = self.s.post(base + "/videos/" + vid + "/playback", headers=headers, data="{}", timeout=20)
                    d = r.json()
                else:
                    req = urllib.request.Request(base + "/videos/" + vid + "/playback",
                                                 data=b"{}", headers=headers, method="POST")
                    with urllib.request.urlopen(req, timeout=20) as resp:
                        d = json.loads(resp.read().decode("utf-8", "ignore"))
                url = ((d.get("data") or {}).get("streams") or {}).get("main", "")
                if url:
                    self.site = base
                    return {"parse": 0, "playUrl": "", "url": url,
                            "header": {"User-Agent": self.header["User-Agent"], "Referer": base + "/"}}
            except Exception:
                continue
        return {"parse": 0, "playUrl": "", "url": ""}
