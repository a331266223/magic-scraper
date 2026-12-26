# Magic Scraper · 公开公告精简版

处理已公开的网页正文、结构化公告列表和有文字层的 PDF。默认入口只接受标准输入。下载单个公开页面须单独调用 `public_get.py`，不自动翻页或跟随链接。

本分支从 [Magic Scraper 8206d57](https://github.com/Abomination81/magic-scraper/tree/8206d57c63ef3b7e45a15d1e35d990f7049a76a2) 派生，沿用 JSON Pointer、记录数组选择和 PDF 原生正文提取的思路与代码。原版 CLI、MCP、浏览器、会话、外部搜索、模型、验证服务和任务调度均已移除。与原版命令及配置不兼容。

阅读 [安全审计](AUDIT.md) 和 [使用边界](SECURITY.md)。Git 历史仍含上游代码。只使用经过核对的精简版提交，切勿将旧版依赖或运行目录合并进来。

## 读取本地资料

使用受支持且已更新的 CPython 3.12。以下为 Windows PowerShell 示例。通过文件重定向保留原始字节。请核对输出文件名，重定向会覆盖同名文件。

```powershell
$job = Start-Process -FilePath python.exe -ArgumentList '-I','-B','magic_scraper.py','html' -RedirectStandardInput .\notice.html -RedirectStandardOutput .\body.json -WindowStyle Hidden -Wait -PassThru
$job.ExitCode
```

下方命令适用于 Windows 命令提示符和 POSIX shell。

```shell
python -I -B magic_scraper.py html < notice.html > body.json
python -I -B magic_scraper.py json < listing.json > rows.json
python -I -B magic_scraper.py json --rows /data/items < listing.json > rows.json
```

- 输入须为 UTF-8，单次最多 2 MiB。输出为 UTF-8 JSON，最多 4 MiB。请先检查退出码和 `state`，再决定是否入库。
- 网页优先提取 main 和 article，找不到时提取普通文本。忽略脚本、隐藏字段和部分导航。少于 40 个非空白字符时不作为正文。页面识别依赖启发式规则，不能证明文本完整。
- JSON 可以指定记录数组路径。默认搜索常见列表，结果有歧义时应明确传入 `--rows`。最多 5,000 行，只保留 `FIELDS` 中的公告字段。值以字符串保存，空值不补写。遇到不支持的行会整批拒绝。
- 退出码 0 表示有正文或记录。退出码 3 包括 `verification_or_login`、`needs_attachment`、`source_error`、`insufficient_text` 和 `empty`。退出码 2 表示输入、大小、隐私检查或参数出错。

## 单独下载一个公开页面

仅用于已确认允许读取的公开静态页面。在 `url.txt` 首行写入没有凭据、参数和片段的 HTTPS 地址。以下使用示意域名，须将允许的域名与输入地址逐字匹配。输出仅供解析，避免直接打开不受信任的原始网页。

```shell
python -I -B public_get.py --allow-host www.example.org < url.txt > response.bin
python -I -B magic_scraper.py html < response.bin > body.json
```

这两条命令使用原生文件重定向。下载失败时退出码为 1，应停止处理。仅支持标准 443 端口、公网 IPv4、简单 ASCII 路径、未压缩且有明确长度的 HTML 或 JSON。上限 2 MiB。没有 Cookie、代理池、重试、重定向和验证处理。不会自动检查站点条款或 robots.txt。不得将路径中的密钥、签名链接或个人标识交给该工具。

## 可选 PDF 正文

仅该工具需要 PyMuPDF。提供的哈希适用于 Windows x64 的 CPython 3.12。在独立环境中安装前请核对 [PyMuPDF 授权](https://pypi.org/project/PyMuPDF/2.0/)，其许可为 AGPL 或商业许可，独立于本仓库的 MIT 许可。仓库不分发安装包。以下命令使用 Windows 命令提示符，在仓库外选择新的环境路径。

```bat
python -m venv ..\pdf-env
..\pdf-env\Scripts\python.exe -I -m pip install --only-binary=:all: --no-deps --require-hashes -r requirements-pdf-win64.txt
..\pdf-env\Scripts\python.exe -I -B pdf_text.py < notice.pdf > pdf-result.json
```

输入不超过 16 MiB、200 页、100 万字符。子进程限时 25 秒。退出码 0 后仍须检查 `state`，无文字页列在从 1 起算的 `blank_pages`。全部无文字时为 `needs_ocr`，部分页无文字时为 `partial`，其他为 `text`。只提取原生文字，不识别图片或提取嵌入文件。失败时退出码为 1。仅处理可信文档。

## 离线测试

```shell
python -I -B test_parser.py
python -I -B test_public_get.py
python -I -B test_pdf.py
```

最后一项在已安装可选依赖的环境中运行。网络测试使用模拟响应，PDF 由测试在内存中创建。测试和工具均不会自行创建任务、安装软件或修改系统设置。
