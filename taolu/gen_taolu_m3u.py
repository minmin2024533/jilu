# -*- coding: utf-8 -*-
# 生成套路回放直播 m3u：最新5页约120条，按时长分组，过滤广告推广
import re, json, urllib.request, concurrent.futures

MIRRORS = ["https://answer.vqcdgpta.cc", "https://wikipedia.wg85t97p.cc",
           "https://ekskxauthor.obifwihr.cc", "https://wanwushequ.io"]
UA = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36"
BAD = re.compile(r"(棋牌|约炮|博彩|赌场|充值|代理|加盟|联系方式|微信|telegram|t\.me|广告|推广)", re.I)

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read().decode("utf-8", "ignore")

def items(base, pages=5):
    out, seen = [], set()
    for p in range(1, pages + 1):
        html = get(base + "/videos/zhibo-huifang/" + (f"page/{p}/" if p > 1 else ""))
        for m in re.finditer(r'"name":\s*"([^"]+)"[\s\S]{0,900}?"duration":\s*"PT(?:(\d+)H)?(?:(\d+)M)?[\s\S]{0,600}?"embedUrl":\s*"[^"]*id=(\d+)"', html):
            title, vid = m.group(1).strip(), m.group(4)
            mins = int(m.group(2) or 0) * 60 + int(m.group(3) or 0)
            group = "套路回放·长片" if mins >= 60 else "套路回放·中片" if mins >= 30 else "套路回放·短片"
            if vid not in seen and not BAD.search(title):
                seen.add(vid); out.append((vid, title, group))
    return out

def stream(base, vid):
    req = urllib.request.Request(base + "/videos/" + vid + "/playback", data=b"{}",
        headers={"User-Agent": UA, "Content-Type": "application/json",
                 "X-Requested-With": "XMLHttpRequest", "Referer": base + "/videos/zhibo-huifang/"}, method="POST")
    with urllib.request.urlopen(req, timeout=25) as r:
        d = json.loads(r.read().decode("utf-8", "ignore"))
    return ((d.get("data") or {}).get("streams") or {}).get("main", "")

def main():
    for base in MIRRORS:
        try:
            lst = items(base)[:120]
            if not lst:
                continue
            with concurrent.futures.ThreadPoolExecutor(10) as ex:
                urls = list(ex.map(lambda it: stream(base, it[0]) if True else "", lst))
            lines = ["#EXTM3U"]
            for (vid, title, group), url in zip(lst, urls):
                if url:
                    lines.append(f'#EXTINF:-1 group-title="{group}",{title.replace(",", "，")}')
                    lines.append(url)
            if len(lines) > 1:
                open("taolu.m3u", "w", encoding="utf-8").write("\n".join(lines) + "\n")
                print("ok", base, (len(lines) - 1) // 2)
                return
        except Exception as e:
            print("fail", base, e)
    raise SystemExit("all mirrors failed")

if __name__ == "__main__":
    main()
