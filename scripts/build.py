# -*- coding: utf-8 -*-
"""
每天自动收集、检测 TVBox/FongMi 单仓接口源，生成 FongMi 可用的多仓 JSON，
并用 FongMi 原生支持的 "2423" 格式加密成看不出内容的文本文件。
"""
import os
import re
import json
import time
import hashlib
import warnings
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from urllib.parse import urlsplit, urlunsplit, urljoin

import requests
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives import padding

warnings.filterwarnings("ignore")

UA = "okhttp/3.15"
TIMEOUT = 10
MIN_SITES = 1
TZ = timezone(timedelta(hours=8))
TVAPP_README = "https://raw.githubusercontent.com/youhunwl/TVAPP/main/README.md"
MIRRORS = ["https://gh-proxy.org/", "https://ghfast.top/", "https://ghproxy.net/"]
WORKERS = 8

# FongMi Decoder "2423" 加密参数：key 16 位以内小写字母数字，iv 固定 13 位
ENC_KEY = "kf7x2mq9"
ENC_IV = "p3v8n6c1z4r2w"

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(BASE, "output")


def log(*a):
    print(*a, flush=True)


def normalize_url(u):
    u = (u or "").strip().strip("`").strip()
    u = re.sub(r"^https:/(?!/)", "https://", u)
    u = re.sub(r"^http:/(?!/)", "http://", u)
    try:
        p = urlsplit(u)
    except Exception:
        return u
    host = p.hostname or ""
    if not host:
        return u
    try:
        host_ascii = host.encode("idna").decode("ascii")
    except Exception:
        host_ascii = host
    netloc = host_ascii
    if p.port:
        netloc += ":%d" % p.port
    return urlunsplit((p.scheme.lower(), netloc, p.path, p.query, ""))


def mirror_url(url):
    """GitHub raw 在国内直连不通，统一改走镜像前缀"""
    try:
        if urlsplit(url).hostname == "raw.githubusercontent.com":
            return MIRRORS[0] + url
    except Exception:
        pass
    return url


def is_json_text(text):
    if not text:
        return False
    t = text.lstrip("\ufeff").lstrip()
    return t.startswith("{") or t.startswith("[")


def http_get(url):
    """取文本。raw.githubusercontent.com 自动尝试各镜像，优先返回 JSON 内容。"""
    if urlsplit(url).hostname == "raw.githubusercontent.com":
        candidates = [MIRRORS[0] + url, MIRRORS[1] + url, MIRRORS[2] + url, url]
    else:
        candidates = [url]
    last = None
    fallback = None
    for u in candidates:
        try:
            r = requests.get(u, headers={"User-Agent": UA, "Accept": "*/*"}, timeout=TIMEOUT, verify=False)
            if r.status_code != 200 or not r.text or not r.text.strip():
                last = Exception("HTTP %s" % r.status_code)
                continue
            txt = r.text
            if is_json_text(txt):
                return txt
            if fallback is None:
                fallback = txt
            last = Exception("not-json-content")
        except Exception as e:
            last = e
    if fallback is not None:
        return fallback
    raise last if last else Exception("fetch failed")


def parse_tvapp(text):
    out = []
    m = re.search(r"^##\s*接口源.*?$(.*?)(?=^##\s)", text, re.S | re.M)
    block = m.group(1) if m else ""
    for line in block.splitlines():
        s = line.strip()
        if "http" not in s:
            continue
        mm = re.match(r"^(\S+)\s*(?:#\s*(.*))?$", s)
        if not mm:
            continue
        url, comment = mm.group(1), (mm.group(2) or "").strip()
        out.append({"name": comment or url, "url": url})
    return out


def load_candidates():
    cands = []
    # 1. 动态解析 TVAPP README（作者更新后自动跟进）
    try:
        txt = http_get(TVAPP_README)
        dyn = parse_tvapp(txt)
        cands.extend(dyn)
        log("[candidates] TVAPP README parsed: %d" % len(dyn))
    except Exception as e:
        log("[candidates] TVAPP README failed: %s" % e)
    # 2. 本地静态候选清单
    p = os.path.join(BASE, "config", "static_sources.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            static = json.load(f)
        cands.extend(static)
        log("[candidates] static list: %d" % len(static))
    seen = set()
    out = []
    for c in cands:
        u = normalize_url(c.get("url"))
        if not u.startswith("http"):
            continue
        k = u.rstrip("/")
        if k in seen:
            continue
        seen.add(k)
        out.append({"name": (c.get("name") or u).strip(), "url": u})
    return out


def clean_child_name(parent, child):
    """把多仓子项名字清理成 父名·子名，去掉装饰符号和“游魂┃”之类前缀"""
    c0 = re.sub(r"[^\w\u4e00-\u9fff\u3000-\u303f]+", " ", child or "").strip()
    c = re.sub(r"^(?:游魂|小盒子|挺好分享|挺好)\s*[┃|｜]?\s*", "", c0).strip()
    c = c or c0 or (child or "").strip()
    p = re.sub(r"(多仓|单仓).*$", "", parent or "").strip() or parent
    if c and p and c.startswith(p):
        return c
    return "%s·%s" % (p, c) if c else p


def validate_single(name, url, depth=0):
    """检测一个地址：单仓 -> 返回自身；多仓 -> 展开一层子仓并逐个检测。"""
    try:
        text = http_get(mirror_url(url))
    except Exception as e:
        return [], "fetch-error: %s" % str(e)[:50]
    text = text.lstrip("\ufeff").strip()
    try:
        j = json.loads(text)
    except Exception:
        return [], "not-json"
    if not isinstance(j, dict):
        return [], "not-object"
    if "msg" in j and "sites" not in j:
        return [], "msg: %s" % str(j.get("msg"))[:40]

    # 多仓：展开一层
    if "urls" in j and depth == 0:
        urls = j.get("urls") or []
        if not isinstance(urls, list) or not urls:
            return [], "empty-depot"
        good, fails = [], 0
        for it in urls:
            if isinstance(it, dict):
                cname = str(it.get("name") or "").strip()
                curl = str(it.get("url") or "").strip()
            else:
                cname, curl = "", str(it).strip()
            if not curl:
                continue
            curl = normalize_url(urljoin(url, curl))
            sub, msg = validate_single(clean_child_name(name, cname) if cname else name, curl, depth=1)
            if sub:
                good.extend(sub)
            else:
                fails += 1
        if not good:
            return [], "depot-all-fail(%d)" % fails
        return good, "depot ok(%d/%d)" % (len(good), len(urls))

    sites = j.get("sites")
    if not isinstance(sites, list) or len(sites) < MIN_SITES:
        return [], "no-sites"
    lives = j.get("lives") if isinstance(j.get("lives"), list) else []
    keys = []
    for s in sites:
        if isinstance(s, dict):
            keys.append(str(s.get("key") or s.get("name") or s.get("api") or ""))
    fp_src = "|".join(sorted(keys)) + "#" + str(len(lives))
    fp = hashlib.sha1(fp_src.encode("utf-8")).hexdigest()[:16]
    return [{
        "name": name,
        "url": mirror_url(url),
        "sites": len(sites),
        "lives": len(lives),
        "fp": fp,
    }], "ok"


def aes_cbc_encrypt(plaintext, key, iv):
    k = (key + "0" * 16)[:16].encode("utf-8")
    v = (iv + "0" * 16)[:16].encode("utf-8")
    padder = padding.PKCS7(128).padder()
    data = padder.update(plaintext.encode("utf-8")) + padder.finalize()
    enc = Cipher(algorithms.AES(k), modes.CBC(v)).encryptor()
    return enc.update(data) + enc.finalize()


def encrypt_2423(plaintext, key=ENC_KEY, iv=ENC_IV):
    """FongMi Decoder 原生可解的格式：hex('$#' + key + '#$' + AES-CBC(json) + iv)"""
    ct = aes_cbc_encrypt(plaintext, key, iv)
    blob = b"$#" + key.encode("utf-8") + b"#$" + ct + iv.encode("utf-8")
    return blob.hex()


def decrypt_2423(data):
    """与 FongMi Decoder.cbc 等价的 Python 解密，用于自检"""
    data = re.sub(r"\s+", "", data).lower()
    raw = bytes.fromhex(data)
    decode = raw.decode("utf-8", errors="replace").lower()
    key = decode[decode.index("$#") + 2:decode.index("#$")]
    key = (key + "0" * 16)[:16]
    iv = decode[-13:]
    iv = (iv + "0" * 16)[:16]
    i = data.index("2324")
    ct = bytes.fromhex(data[i + 4: len(data) - 26])
    dec = Cipher(algorithms.AES(key.encode("utf-8")), modes.CBC(iv.encode("utf-8"))).decryptor()
    pt = dec.update(ct) + dec.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    return (unpadder.update(pt) + unpadder.finalize()).decode("utf-8")


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    start = time.time()
    cands = load_candidates()
    log("[build] candidates: %d" % len(cands))

    def work(c):
        return c, validate_single(c["name"], c["url"])

    results = []
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for c, (items, msg) in ex.map(work, cands):
            results.append((c, items, msg))

    valid = []
    report = []
    seen_urls = set()
    seen_fp = set()
    for i, (c, items, msg) in enumerate(results, 1):
        report.append({"name": c["name"], "url": c["url"], "result": msg, "kept": len(items)})
        log("[%02d/%02d] %-22s %s | %s" % (i, len(cands), msg[:22], c["name"], c["url"]))
        for it in items:
            ku = it["url"].rstrip("/").lower()
            kf = it["fp"]
            if ku in seen_urls or kf in seen_fp:
                continue
            seen_urls.add(ku)
            seen_fp.add(kf)
            valid.append(it)

    # 同名去重
    name_count = {}
    for it in valid:
        n = it["name"]
        if n in name_count:
            name_count[n] += 1
            it["name"] = "%s #%d" % (n, name_count[n])
        else:
            name_count[n] = 1

    now = datetime.now(TZ)
    multi = {"urls": [{"name": it["name"], "url": it["url"]} for it in valid]}
    plain = json.dumps(multi, ensure_ascii=False, indent=1)
    with open(os.path.join(OUT_DIR, "multi.json"), "w", encoding="utf-8") as f:
        f.write(plain)

    enc = encrypt_2423(plain)
    assert decrypt_2423(enc) == plain, "encrypt roundtrip failed"
    with open(os.path.join(OUT_DIR, "cover.png"), "w", encoding="utf-8") as f:
        f.write(enc)

    rep = {
        "updated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "candidates": len(cands),
        "valid": len(valid),
        "elapsed": round(time.time() - start, 1),
        "details": report,
        "entries": valid,
    }
    with open(os.path.join(OUT_DIR, "report.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)

    log("[build] done: candidates=%d valid=%d elapsed=%.1fs" % (len(cands), len(valid), time.time() - start))
    for i, it in enumerate(valid, 1):
        log("  %02d %s | sites=%d lives=%d | %s" % (i, it["name"], it["sites"], it["lives"], it["url"]))


if __name__ == "__main__":
    main()