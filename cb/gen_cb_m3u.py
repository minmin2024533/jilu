#!/usr/bin/env python3
"""Chaturbate 亚洲房直播 m3u 生成器。
只保留免费公开房：current_show=public；private/group/away/hidden、
标题带 ticket/门票的门票房、换 token 失败的，一律不进列表。
"""
import concurrent.futures
import json
import re
import subprocess
import urllib.parse

API = ("https://chaturbate.com/api/public/affiliates/onlinerooms/"
       "?wm=6yvqT&client_ip=request_ip&format=json&limit=500&gender=f&region=asia")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
MAX_ROOMS = 100
COUNTRY = {"CN": "中国", "TW": "台湾", "HK": "香港", "PH": "菲律宾", "VN": "越南",
           "TH": "泰国", "JP": "日本", "KR": "韩国", "IN": "印度", "ID": "印尼",
           "MY": "马来西亚", "SG": "新加坡", "LK": "斯里兰卡", "KZ": "哈萨克斯坦"}
CN_FIRST = {"CN", "TW", "HK"}
BLOCK = re.compile(r"ticket|门票|🎫|🎟|telegram|whatsapp|wechat|微信|onlyfans|fansly|promo|广告|加群|联系", re.I)


def fetch_rooms():
    out = subprocess.run(["curl", "-s", "--max-time", "60", "-A", UA, API],
                         capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    rooms = [x for x in data.get("results", [])
             if x.get("current_show") == "public" and x.get("username")
             and not BLOCK.search(x.get("room_subject") or "")
             and not BLOCK.search(x["username"])]
    rooms.sort(key=lambda x: (0 if x.get("country") in CN_FIRST else 1,
                              -(x.get("num_users") or 0)))
    return data.get("count", len(rooms)), rooms[:MAX_ROOMS]


def stream_url(username):
    try:
        out = subprocess.run(
            ["curl", "-s", "--max-time", "20", "-A", UA,
             "-H", "X-Requested-With: XMLHttpRequest",
             "-e", f"https://chaturbate.com/{username}/",
             "--data", urllib.parse.urlencode({"room_slug": username, "bandwidth": "high"}),
             "https://chaturbate.com/get_edge_hls_url_ajax/"],
            capture_output=True, text=True).stdout
        d = json.loads(out)
        return d.get("url") if d.get("success") else None
    except Exception:
        return None


def main():
    total, rooms = fetch_rooms()
    with concurrent.futures.ThreadPoolExecutor(max_workers=20) as ex:
        urls = list(ex.map(lambda x: stream_url(x["username"]), rooms))
    lines = ["#EXTM3U"]
    ok = cn = 0
    for x, u in zip(rooms, urls):
        if not u:
            continue
        label = COUNTRY.get(x.get("country"), "亚洲")
        name = f"[{label}] {x['username']}".replace(",", " ")
        lines.append(f'#EXTINF:-1 group-title="Chaturbate亚洲",{name}')
        lines.append(u)
        ok += 1
        if x.get("country") == "CN":
            cn += 1
    with open("cb.m3u", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"asia_total={total} free_public_top={len(rooms)} in_m3u={ok} china={cn}")


if __name__ == "__main__":
    main()
