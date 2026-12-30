# tvbox-multirepo

TVBox / FongMi 多仓源自动检测与加密输出（仅供个人学习与自用）。

## 怎么用

在 FongMi 的 **设置 → 点播** 里填下面这个固定地址（直接复制整行）：

```
https://raw.githubusercontent.com/xfsmyzwl/tvbox-multirepo/main/output/cover.png
```

备用（IPv4 网络 / 电视盒子可用，Gitee 镜像）：

```
https://gitee.com/bbqh/static-assets/raw/master/assets/cover.png
```

文件内容已用 FongMi 原生支持的 `2423` 格式加密（AES-CBC），普通打开只是一串十六进制字符；FongMi 拉取后会自动解密并列出所有可用仓库，选中其中一个即可。

## 它怎么工作

- `.github/workflows/update.yml`：GitHub Actions 每 6 小时（也可手动触发）运行一次。
- `scripts/build.py`：抓取 `youhunwl/TVAPP` README 与 `config/static_sources.json` 里的候选接口源，并发检测；单仓直接校验 `sites/lives`，多仓展开一层子项逐个检测；按 URL 与站点指纹去重，最后生成：
  - `output/multi.json`：明文多仓清单（`{"urls":[{"name","url"}]}`，供排查用）
  - `output/cover.png`：加密后的订阅文件（FongMi 实际读取的就是它）
  - `output/report.json`：检测明细
- Actions 会把 `output/` 的更新提交回本仓库。
- 若在本仓库 Secrets 里配置 `GITEE_TOKEN`，工作流还会调用 `scripts/sync_gitee.py` 把 `output/cover.png` 同步到 Gitee 仓库 `bbqh/static-assets` 的 `assets/cover.png`。

## 本地运行

```bash
pip install requests cryptography
python scripts/build.py
# 可选：同步到 Gitee（需要环境变量 GITEE_TOKEN）
python scripts/sync_gitee.py output/cover.png
```