#!/usr/bin/env python3
"""Плейлисти M3U-ро аз рӯйхати ройгони iptv-org месозад.

Истифода:
    python3 build.py                 # бо танзимоти config.json
    python3 build.py --no-check      # бе санҷиши стримҳо (тезтар)
    python3 build.py -o public/playlist.m3u
"""
import argparse, csv, io, json, os, re, sys, urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

RAW = "https://raw.githubusercontent.com/iptv-org"
API = "https://api.github.com/repos/iptv-org/iptv/contents/streams"
UA = "Mozilla/5.0 (iptv-playlist-builder)"

CATEGORIES = {
    "news": "Хабар", "movies": "Кино", "series": "Сериал", "kids": "Кӯдакон",
    "animation": "Кӯдакон", "music": "Мусиқӣ", "sports": "Варзиш",
    "documentary": "Ҳуҷҷатӣ", "education": "Таълимӣ", "entertainment": "Фароғат",
    "comedy": "Фароғат", "religious": "Динӣ", "general": "Умумӣ",
    "culture": "Фарҳанг", "lifestyle": "Тарзи ҳаёт", "cooking": "Тарзи ҳаёт",
    "travel": "Тарзи ҳаёт",
}


def fetch(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def stream_files():
    """Номи ҳамаи файлҳои streams/*.m3u (масалан ru.m3u, ru_ntv.m3u)."""
    try:
        return [x["name"] for x in json.loads(fetch(API)) if x["name"].endswith(".m3u")]
    except Exception as e:
        print("! GitHub API:", e, "— бо git кӯшиш мекунам", file=sys.stderr)
    try:  # захира: танҳо рӯйхати файлҳо бе мундариҷа (хеле сабук)
        import subprocess, tempfile
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--no-checkout",
                            "https://github.com/iptv-org/iptv", d], check=True)
            out = subprocess.run(["git", "-C", d, "ls-tree", "--name-only", "HEAD", "streams/"],
                                 check=True, capture_output=True, text=True).stdout
            return [os.path.basename(p) for p in out.split() if p.endswith(".m3u")]
    except Exception as e:
        print("! рӯйхати файлҳо гирифта нашуд:", e, file=sys.stderr)
        return None


def parse_m3u(text):
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        if lines[i].startswith("#EXTINF"):
            ext, opts, j = lines[i], [], i + 1
            while j < len(lines) and lines[j].startswith("#"):
                opts.append(lines[j]); j += 1
            url = lines[j].strip() if j < len(lines) else ""
            i = j + 1
            if url:
                yield ext, opts, url
        else:
            i += 1


def check(item, timeout):
    """True, агар стрим ҷавоб диҳад."""
    _, _, opts, url = item[:4]
    headers = {"User-Agent": UA}
    for o in opts:  # #EXTVLCOPT:http-user-agent=... / http-referrer=...
        if o.startswith("#EXTVLCOPT:http-user-agent="):
            headers["User-Agent"] = o.split("=", 1)[1]
        elif o.startswith("#EXTVLCOPT:http-referrer="):
            headers["Referer"] = o.split("=", 1)[1]
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status < 400 and len(r.read(512)) > 0
    except Exception:
        return False


def build(cfg, do_check):
    channels = {r["id"]: r for r in csv.DictReader(io.StringIO(fetch(f"{RAW}/database/master/data/channels.csv")))}
    logos = {}
    for r in csv.DictReader(io.StringIO(fetch(f"{RAW}/database/master/data/logos.csv"))):
        if r["channel"] not in logos or not r["feed"]:
            logos[r["channel"]] = r["url"]

    # забонҳои ҳар канал (аз feeds.csv)
    feed_langs, chan_langs = {}, {}
    for r in csv.DictReader(io.StringIO(fetch(f"{RAW}/database/master/data/feeds.csv"))):
        langs = {x for x in (r.get("languages") or "").split(";") if x}
        feed_langs[(r["channel"], r["id"])] = langs
        chan_langs.setdefault(r["channel"], set()).update(langs)
    want = set(cfg.get("languages") or [])
    keep_unknown = set(cfg.get("unknown_language_keep_countries") or [])

    files = stream_files()

    # манбаъҳо: аввал кишварҳо, баъд гурӯҳҳои ҷаҳонӣ аз рӯи жанр (масалан варзиш)
    sources = []
    for country in cfg["countries"]:
        code = country["code"]
        if files is None:
            names = [f"{code}.m3u"]
        else:
            names = sorted(f for f in files if f == f"{code}.m3u" or f.startswith(f"{code}_"))
        sources.append((country, names, None))
    for wg in cfg.get("world_groups", []):
        names = sorted(files) if files else []
        sources.append(({"name": wg["name"]}, names, set(wg["categories"])))

    needed = sorted({n for _, names, _ in sources for n in names})
    def get(name):
        try:
            return name, fetch(f"{RAW}/iptv/master/streams/{name}")
        except Exception as e:
            print("!", name, e, file=sys.stderr); return name, ""
    with ThreadPoolExecutor(16) as ex:
        texts = dict(ex.map(get, needed))

    items, seen = [], set()
    for idx, (country, names, only_cats) in enumerate(sources):
        for name in names:
            for ext, opts, url in parse_m3u(texts.get(name, "")):
                title = ext.split(",", 1)[1] if "," in ext else ""
                if cfg.get("skip_geo_blocked") and "Geo-blocked" in title: continue
                if cfg.get("skip_not_24_7") and "Not 24/7" in title: continue
                if "/udp/" in url or "/rtp/" in url: continue
                m = re.search(r'tvg-id="([^"]*)"', ext)
                tvg_id = m.group(1) if m else ""
                cid = tvg_id.split("@")[0]
                ch = channels.get(cid, {})
                if ch.get("is_nsfw") == "TRUE": continue
                if want:
                    feed = tvg_id.split("@")[1] if "@" in tvg_id else ""
                    langs = feed_langs.get((cid, feed)) or chan_langs.get(cid) or set()
                    if langs:
                        if not want.intersection(langs): continue
                    elif country.get("code") not in keep_unknown:
                        continue
                cats = [c for c in (ch.get("categories") or "").split(";") if c]
                if only_cats is not None and not only_cats.intersection(cats): continue
                clean = re.sub(r"\s*\[[^]]*\]", "", title).strip()
                if country.get("split_by_category"):
                    group = f'{country["name"]} | {CATEGORIES.get(cats[0], "Дигар") if cats else "Дигар"}'
                else:
                    group = country["name"]
                key = (cid or clean.lower(), url)
                if key in seen: continue
                seen.add(key)
                items.append([idx, group, opts, url, tvg_id, cid or clean.lower(), clean, logos.get(cid, "")])

    if do_check:
        print(f"Санҷиши {len(items)} стрим...", file=sys.stderr)
        with ThreadPoolExecutor(cfg.get("check_threads", 40)) as ex:
            ok = list(ex.map(lambda it: check([None, None, it[2], it[3]], cfg.get("check_timeout_sec", 10)), items))
        # кишварҳое, ки санҷида намешаванд (серверҳояшон шояд хориҷиёнро нагузоранд)
        skip = {i for i, c in enumerate(cfg["countries"]) if c.get("check") is False}
        ok = [good or it[0] in skip for it, good in zip(items, ok)]
        alive = sum(ok)
        print(f"Корӣ: {alive} аз {len(items)}", file=sys.stderr)
        if alive < len(items) * 0.2:
            # эҳтимол интернет ё сервер мушкил дорад — ҳеҷ чизро ҳазф намекунем
            print("! Каналҳои корӣ хеле кам — санҷиш нодида гирифта шуд", file=sys.stderr)
        else:
            items = [it for it, good in zip(items, ok) if good]

    # аз ҳар канал танҳо як стрими кории аввалинро нигоҳ медорем
    final, used = [], set()
    for it in items:
        if it[5] in used: continue
        used.add(it[5]); final.append(it)
    final.sort(key=lambda it: (it[0], it[1], it[6].lower()))

    head = "#EXTM3U" + (f' x-tvg-url="{cfg["epg_url"]}"' if cfg.get("epg_url") else "")
    out = [head]
    for _, group, opts, url, tvg_id, _, name, logo in final:
        attrs = f'tvg-id="{tvg_id}" tvg-name="{name}"' + (f' tvg-logo="{logo}"' if logo else "")
        out.append(f'#EXTINF:-1 {attrs} group-title="{group}",{name}')
        out.extend(opts)
        out.append(url)
    stats = Counter(it[1] for it in final)
    return "\n".join(out) + "\n", stats


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser()
    ap.add_argument("-c", "--config", default=os.path.join(here, "config.json"))
    ap.add_argument("-o", "--output", default=os.path.join(here, "public", "playlist.m3u"))
    ap.add_argument("--no-check", action="store_true", help="стримҳоро насанҷед")
    a = ap.parse_args()
    cfg = json.load(open(a.config, encoding="utf-8"))
    text, stats = build(cfg, cfg.get("check_streams", True) and not a.no_check)
    if sum(stats.values()) < 20 and os.path.exists(a.output):
        sys.exit("! Плейлисти нав қариб холӣ аст — файли пештара нигоҳ дошта шуд")
    os.makedirs(os.path.dirname(os.path.abspath(a.output)), exist_ok=True)
    tmp = a.output + ".tmp"
    open(tmp, "w", encoding="utf-8").write(text)
    os.replace(tmp, a.output)
    for g, n in stats.items():
        print(f"{n:5}  {g}")
    print(f"ҲАМАГӢ: {sum(stats.values())} канал → {a.output}")


if __name__ == "__main__":
    main()
