# QQ 空间说说 JSON 服务

这个脚本会打开独立的 Chromium 让你扫码登录一次，把登录状态（Cookie）保存到本地，随后用同一份登录状态依次抓取多个 QQ 空间。所有说说会按时间从新到旧合并，正文可输出为 Markdown 或 HTML，并通过本地 HTTP 端口返回 JSON 或 YAML。

当前实现按 2026 年 QQ 空间 PC 版“说说”页面实际使用的分页列表响应编写，不需要把你日常 Chrome 的 Cookie 导出给脚本。

## 1. 安装

需要 Python 3.10 或更高版本。Windows PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m playwright install chromium
```

如果终端提示找不到 `python`，先从 [Python 官网](https://www.python.org/downloads/) 安装 Python，并在安装器中勾选 **Add Python to PATH**。

## 2. 添加 QQ 号

编辑 `config.json` 的 `accounts`。可以添加任意多个能被当前登录 QQ 访问的空间：

```json
{
  "accounts": [
    {
      "uin": "3131421042",
      "tags": ["QQ空间", "我"]
    },
    {
      "uin": "123456789",
      "tags": ["朋友"],
      "author": "可选的作者名覆盖",
      "avatar": "https://example.com/avatar.png"
    }
  ]
}
```

不填写 `author` 和 `avatar` 时，会自动读取空间里的昵称和头像。默认每个 QQ 最多读取最近 100 条；可用 `max_posts_per_user` 调小，明确设为 `0` 才会尝试读取全部。

## 3. 扫码登录并保存 Cookie

```powershell
python qzone_server.py login
```

浏览器打开后使用手机 QQ 扫码。成功后浏览器会自动关闭，状态保存在 `data/storage_state.json`。这个文件等同于登录凭据，不要发给别人或提交到 Git。登录状态和包含私人说说的 `data/qzone.json` 都已经加入 `.gitignore`。

## 4. 配置 PicGo 图床

先在 PicGo 2.4.0 或更高版本中配置并选中要使用的图床，然后确认 PicGo Server 已开启。默认地址是 `http://127.0.0.1:36677`；可用下面的命令检查：

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:36677/heartbeat
```

项目的 `config.json` 已默认开启图片转存：

```json
{
  "picgo_enabled": true,
  "picgo_server_url": "http://127.0.0.1:36677",
  "picgo_failure_mode": "keep_original",
  "picgo_upload_avatars": true
}
```

脚本会下载说说中的 Markdown 图片和作者头像，通过 `multipart/form-data` 调用 PicGo 的 `POST /upload`，再替换 JSON/YAML 里的链接。原图与图床链接的映射保存在 `data/picgo-images.json`，所以同一张原图不会重复上传；该文件也已加入 `.gitignore`。

多图说说会生成自带样式的 QQ 风格网格：2 张为 `1x2`、3 张为 `1x3`、4 张为 `2x2`；5 张及以上统一使用 3 列、N 行的 `3xN` 形式，不限制总图片数。缩略图使用方形裁切，点击会打开图床原图；单图保持自适应比例。Markdown 输出使用合法的内嵌 HTML，因此不需要调用方额外加载 CSS。

`keep_original` 表示单张图片失败时记录警告并保留原链接；如果要求任何图片失败都中止导出，可改成 `"picgo_failure_mode": "error"`。如果 PicGo Server 设置了 secret，推荐在启动脚本前设置环境变量，不要把密钥写入仓库：

```powershell
$env:PICGO_SERVER_SECRET = "你的 PicGo Server secret"
```

PicGo Server API 的官方说明见 [PicGo 高级技巧](https://picgo.github.io/PicGo-Doc/zh/guide/advance.html#picgo-server的使用)。

## 5. 导出或启动服务

只导出一次：

```powershell
python qzone_server.py export
```

启动本地服务（启动时会先刷新数据；Cookie 缺失或过期时会自动打开扫码页）：

```powershell
python qzone_server.py serve
```

访问：

- `http://127.0.0.1:8787/qzone.json`：缓存未过期时直接返回，否则刷新后返回。
- `http://127.0.0.1:8787/qzone.json?content=html`：相同数据，但 `content` 转成 HTML。
- `http://127.0.0.1:8787/qzone.json?content=markdown`：明确返回 Markdown 正文。
- `http://127.0.0.1:8787/qzone.yml`：返回 YAML，`content` 使用 `|` 块文本格式。
- `http://127.0.0.1:8787/qzone.yaml`：与 `/qzone.yml` 相同。
- `http://127.0.0.1:8787/qzone.json?refresh=1`：强制重新抓取。
- `http://127.0.0.1:8787/healthz`：服务状态。

输出结构：

```json
[
  {
    "author": "bl333",
    "avatar": "https://qlogo3.store.qq.com/...",
    "date": "2026-07-22 12:36:15",
    "content": "正文内容\n\n![](https://example.com/photo.jpg)",
    "key": "3131421042-72b1a5bac048606a4ac70000",
    "tags": ["QQ空间"]
  }
]
```

## 常用配置

- `host`：默认 `127.0.0.1`，只允许本机访问。确实需要局域网访问时可改为 `0.0.0.0`，并自行配置防火墙。
- `port`：默认 `8787`。
- `cache_ttl_seconds`：缓存秒数，默认 300。
- `max_posts_per_user`：每个 QQ 最多读取的说说数，默认 100；设为 `0` 表示不限制。
- `headless`：抓取时是否隐藏浏览器；遇到页面兼容问题可改成 `false`。
- `max_load_more`：单个空间最多点击“查看更多动态”的次数，用于防止页面异常导致死循环。
- `cors_origin`：默认 `*`，方便本地博客前端读取 JSON。
- `yaml_output_file`：YAML 文件路径，默认 `data/qzone.yml`。
- `content_format`：磁盘 JSON/YAML 的正文格式，可设为 `markdown`（默认）或 `html`。
- `picgo_enabled`：是否通过 PicGo 转存正文图片和头像。
- `picgo_server_url`：PicGo Server 地址，默认 `http://127.0.0.1:36677`。
- `picgo_failure_mode`：上传失败时使用 `keep_original` 保留原链接，或使用 `error` 中止。
- `picgo_batch_size`：每次交给 PicGo 的图片数，默认 10。
- `picgo_download_workers`：并发下载原图的线程数，默认 4。
- `picgo_max_image_bytes`：允许的单张图片最大字节数，默认 25 MiB。
- `picgo_upload_avatars`：是否同时转存作者头像，默认开启。
- `picgo_cache_file`：原图到图床链接的映射文件，默认 `data/picgo-images.json`。

也可以只在单次导出时覆盖格式：

```powershell
python qzone_server.py export --content-format html
```

HTTP 查询参数只改变本次响应，不会改写配置；例如 `/qzone.yml?content=html` 会返回 `content` 为 HTML 的 YAML。

若页面提示没有访问权限，脚本不会尝试绕过好友权限、独立密码或访问限制；当前登录 QQ 必须本来就能查看目标空间。
