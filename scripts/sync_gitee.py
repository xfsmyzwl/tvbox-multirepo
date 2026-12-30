# -*- coding: utf-8 -*-
"""把生成好的加密文件同步到 Gitee 公开仓库，供手机/电视 FongMi 订阅。"""
import os
import sys
import base64
import hashlib

import requests

TOKEN = os.environ.get("GITEE_TOKEN", "").strip()
OWNER = os.environ.get("GITEE_OWNER", "bbqh").strip()
REPO = os.environ.get("GITEE_REPO", "static-assets").strip()
BRANCH = os.environ.get("GITEE_BRANCH", "master").strip()
PATH = os.environ.get("GITEE_PATH", "tv.png").strip()
LOCAL = sys.argv[1] if len(sys.argv) > 1 else "output/cover.png"


def git_blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def main():
    if not TOKEN:
        print("GITEE_TOKEN missing")
        sys.exit(2)
    data = open(LOCAL, "rb").read()
    api = "https://gitee.com/api/v5/repos/%s/%s/contents/%s" % (OWNER, REPO, PATH)
    local_sha = git_blob_sha(data)

    r = requests.get(api, params={"access_token": TOKEN, "ref": BRANCH}, timeout=25)
    sha = None
    info = None
    if r.status_code == 200:
        try:
            info = r.json()
        except Exception:
            info = None
    if isinstance(info, dict) and info.get("sha"):
        sha = info.get("sha")
        if sha == local_sha:
            print("[gitee] unchanged, sha=%s" % sha)
            return
    elif r.status_code not in (200, 404):
        print("[gitee] get failed: %s %s" % (r.status_code, r.text[:200]))

    form = {
        "access_token": TOKEN,
        "content": base64.b64encode(data).decode("ascii"),
        "message": "sync %s" % local_sha[:8],
        "branch": BRANCH,
    }
    if sha:
        form["sha"] = sha
        resp = requests.put(api, data=form, timeout=30)
    else:
        resp = requests.post(api, data=form, timeout=30)
    print("[gitee] %s -> %s %s" % ("update" if sha else "create", resp.status_code, resp.text[:160]))
    if resp.status_code not in (200, 201):
        sys.exit(3)


if __name__ == "__main__":
    main()
