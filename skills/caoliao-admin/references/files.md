# 图片、文件与视频上传

## 工具速查

### 场景工具

| 工具 | 关键参数 | 返回与注意事项 |
|---|---|---|
| `assets_request_upload` | `files:[{file_name,mime_type,size}],idempotency_key` | 每个文件的 `file_key` 和一条上传命令 `upload.commands`；申请不代表已上传 |
| `assets_get_upload` | `file_key` | 仅在上传结果不明或建码返回 ASSET_NOT_AVAILABLE 时使用；`uploading/temporary_available/failed/expired` |

## 三步完成

远程 MCP 读不到用户电脑上的文件，所以上传由客户端本地执行一条命令完成。整个过程只有三步，不需要逐个文件查询状态。

1. **一次申请**：读取每个文件的文件名、MIME 和实际字节数，调用一次 `assets_request_upload`，用 `files` 列出全部文件（最多 50 个，更多分批），整批共用一个 `idempotency_key`。

   ```json
   {"request":{"idempotency_key":"RUN-photos-1","files":[{"file_name":"IT-001.jpg","mime_type":"image/jpeg","size":12345},{"file_name":"IT-002.png","mime_type":"image/png","size":67890}]}}
   ```

   返回 `files`（每个文件的 `file_key`、`state`）和 `upload`（`batch_url`、`commands`）。

2. **一条命令上传**：文件在同一个目录时，原样执行 `upload.commands.python`，只把 `<文件所在目录>` 换成实际目录。它自己取回整批凭证并上传所有 `state=uploading` 的文件，每行输出一个 `file_key` 和 `200`。

   - 文件分散在不同目录，或没有 Python：按 `upload.commands.curl` 逐个上传，替换本地路径、该文件的 MIME 和 `n`。
   - 文件较多（十个以上）或需要并发：用随包脚本，见下文。

3. **直接建码**：命令输出 200 就是上传完成，把 `file_key` 直接用于建码或预校验。服务端在建码时校验文件是否到位，不需要先调 `assets_get_upload`。

`state` 已是 `temporary_available` 的文件（同一幂等键重试时会出现）不用再传。带 `error` 的文件单独处理，不影响其他文件。

## 什么时候查询状态

只有这几种情况才调 `assets_get_upload`：

- 上传命令没有输出 200、中途报错或断线，不确定文件是否传上去。
- 建码或预校验返回 `ASSET_NOT_AVAILABLE`：码没有建成。查询该 `file_key`，仍是 `uploading` 就重新执行上传命令，然后用原幂等键重试建码。

`failed` 按 `error_code` 处理；`expired` 需要重新申请。结果不明时先查原 `file_key`，不换幂等键重新申请。

申请就被拒：
- 参数报“不支持的文件类型”或“文件名须以…结尾”：按文件真实类型填 `mime_type`，扩展名与之对应，不改用 `application/octet-stream`。
- 返回 `ASSET_INVALID_REQUEST`：当前连接的服务暂不支持这类文件（例如还没开放视频）。先核对调用的是不是用户指定的那个草料连接，不要改文件名、改类型反复重试；确实不支持就如实告诉用户。

## 随包上传脚本

文件多、分散在多个目录或需要并发时使用。脚本只取凭证和传文件，不调用 MCP、不读取 OAuth token、不重试。

```text
python scripts/upload_file.py --batch "<upload.batch_url>" --dir "<文件所在目录>"
python scripts/upload_file.py --batch "<upload.batch_url>" --dir "<目录>" --map "IT-002.png=D:/其他目录/照片2.png"
node scripts/upload_file.cjs --batch "<upload.batch_url>" --dir "<文件所在目录>"
```

- 按申请时的 `file_name` 在 `--dir` 里找本地文件；不在该目录的文件用 `--map 文件名=本地路径` 指定（仅 Python 版，可重复）。
- 同时最多 4 个上传，输出一行 JSON：`items` 里每个文件的 `file_name`、`file_key`、`ok`、`state`。`ok=true` 的文件直接用于建码。
- Python 版需要 3.10+，Node 版需要 18+ 且与 transfer.cjs 同目录；都只用标准库，不用为上传安装另一套运行时。两者都没有时用 `upload.commands.curl`。

## 注意事项

- 视频支持 mp4、mov、avi、flv、webm（MIME 分别为 video/mp4、video/quicktime、video/x-msvideo、video/x-flv、video/webm），单个最大 1GB，免费版 500MB 在建码时校验；其他文件最大 20MB。视频较大时用随包脚本或 curl 命令上传（按文件流发送），不用 `upload.commands.python`。
- 申请时保留原文件名和扩展名；`size` 必须是实际字节数，上传凭证和它绑定，不一致会被存储拒绝。
- `batch_url` 和取回的地址含短期凭证：不展示给用户、不写进报告或仓库，不手抄签名地址。上传是对存储直接 PUT 文件原始字节，不是 multipart 或 base64，不带 OAuth/API token。
- `file_key` 只能由同组织、同操作者使用，不是授权凭证；不引用历史 key，也不自行拼接永久路径。临时文件在建码保存时转为永久，最终地址以建码读回为准。
- 客户端没有本地执行能力时如实说明这一步做不了，保留已完成的准备；不让用户导出 token 或复制凭证。
- 读回附件时核对文件名与原文件一致；用户反馈扫码页显示空白或未命名时，保留码链接和文件引用用于排查，不据此自动重传或重复建码。

## 旧环境

当前连接的 `assets_request_upload` schema 没有 `files` 参数时，说明服务端还是旧版：改为每个文件申请一次（`file_name,mime_type,size,idempotency_key`），执行各自返回的 `upload.commands`，其余步骤不变。

多文件与照片匹配见 [本地数据准备](local-preparation.md)，失败情形见 [错误处理](errors.md)。对用户只输出来源条目、结果和业务错误，不输出凭证。
