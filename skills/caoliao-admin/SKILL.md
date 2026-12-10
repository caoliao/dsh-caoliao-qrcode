---
name: caoliao-admin
description: 搜索或按系统分类选择官方模板并准备、执行批量建码；通过草料 MCP 查询二维码、表单记录及后续动态、扫描量与组织指标；创建静态码、跳转码、图片/文件码、图文展示码、基础信息模板和批量子码，上传图片附件，创建填写表单及周期；查询周期计划、完成与未完成的具体码，确认当前组织和可用能力。支持现有标签样式的预览与单张
  A4 PDF 导出。适用于产品展示、通讯录、设备台账、巡检及草料数据分析；按用户场景读取对应说明。
metadata:
  display_name: 草料管理助手
  display_name_en: Caoliao Admin
  description_zh: 选择官方模板直接建码，查询草料数据与扫描量，创建图文展示码、模板和表单；查询周期计划及未完成设备，确认组织与可用能力。
  description_en: Select official templates and prepare and execute QR code creation;
    query Caoliao data and scan metrics; create product pages with text, images and
    links, templates and forms, upload assets, inspect recurring plans and unfinished
    checks, and discover the current organization and capabilities.
  version: 2026.1210.0
  author: 草料二维码
  source_skill_version: 2026.1210.0
---

# 草料 MCP

## DeepSeek Harness 使用约定

- 本节是构建时添加的平台说明，业务说明仍以随包正文和当前 MCP schema 为准。
- 先确认草料 MCP 已连接。默认服务名为 caoliao-qrcode，Harness 的模型工具名形如
  `mcp__caoliao-qrcode__auth_get_context`。正文中的 auth_get_context 等是原始工具名；
  应选择当前宿主实际提供的工具，不把模型可见前缀作为 tools/call 的 name 发送。
- 配套插件通过侧栏“草料二维码”中的“连接草料账号”完成 OAuth 登录并自动添加 MCP。
  组织由 OAuth 连接决定，不能在入参中切换。不要求用户提供 API Key 或 OAuth token。
- Skill 加载结果提供资源目录。references、examples、scripts 都相对此目录解析；
  执行脚本时使用完整路径，输入/输出路径使用用户工作区的完整路径，正确引用含空格路径。
  不在安装目录保存上传 ticket 或用户文件。
- 优先使用已有 Node 18+ 执行 cjs helper；prepare_batch.py 需要 Python 3.10+，
  若缺少 Python，先说明依赖，不在全局自动安装。上传只传 MCP 签发的字节凭证，
  不额外索取 API Key，也不把签名地址写进用户回复。
- MCP 返回 data/structuredContent 时保留业务错误、notes 和截断提示；文本 JSON 同样检查。
  图片或资源链接在宿主中的展示依赖其能力，不能把“收到 URL”当作“文件已下载”。

帮助用户把表格、照片和文件整理成草料二维码，搭建填写表单、培训测验与巡检任务，并查询记录、答题成绩、后续动态、完成情况和扫码数据。用户用自然语言描述需求，你负责选择工具、匹配资料和整理结果，无需让用户学习接口参数。

使用用户已连接的草料 MCP，按当前工具 schema 和授权范围执行。组织由连接凭证决定，不需要为了建码先查询组织；已明确的任务和目标不重复询问。

默认 `/mcp` 连接已做分层瘦身：仅直出高频核心工具与动态入口四件套（`caoliao_find_actions`、`caoliao_describe_action`、`caoliao_read`、`caoliao_write`）。当快速通道或各场景文档提到的扩展工具（跳转码、聚合码、静态码、额度查询 `usage_get`、巡检周期、官方模板库、标签导出、分区共用/单码模板、扩展编辑等）未出现在当前连接的 `tools/list` 时，先用 `caoliao_find_actions` 检索动作，再用 `caoliao_describe_action` 查看扁平参数与所需 scope，最后按 `impact` 调 `caoliao_read` 或 `caoliao_write` 执行（`arguments` 直接传扁平字段对象，不再包一层 `request`）。高危删除工具默认不在动态目录中，需连接显式启用 `delete` 分组。

## 快速通道

下面这些常见任务按表里的步骤直接做：不必再读参考文档，不必先查组织、权限或分区，也不必先向用户提问。

| 用户要什么 | 步骤 |
|---|---|
| 把几张图片或几个文件生成二维码 | ① 读取每个文件的字节数 ② `assets_request_upload` 用 `files` 一次申请全部文件 ③ 执行返回的 `upload.commands.python`，只替换目录 ④ 并行调用 `qrcodes_create`，每个文件一个码：图片用 `components:[{"type":"image","file_key":"..."}]`，文件用 `"type":"file"` |
| 多张图片放进同一个码 | 前三步相同，④ 改为一次 `qrcodes_create`：`components:[{"type":"gallery","items":[{"file_key":"..."}]}]`，最多 10 张 |
| 扫码打开一个网址 | `qrcodes_create_url_jump`，传 `name` 和 `url` |
| 一个码放多个链接 | `qrcodes_create_multi_url`，`links` 每项有 `title` 和 `url` |
| 内容固定的静态码 | `static_qrcodes_create`，`type` 为 text 或 url |

- 默认值：用户没指定分区就不传 project_id，服务端用默认分区（开了分区的组织是初始分区），结果里的 project_id 是实际分区；没指定名称就用文件名（去掉扩展名）或网页标题；多个文件默认每个文件一个码，用户说“放在一个码里”才合并。按默认值直接做，在结果里说明用了哪些默认值。
- 上传命令输出 200 即可建码，不调用 `assets_get_upload`；只有上传结果不明或建码返回 ASSET_NOT_AVAILABLE 时才查询，见[文件上传](references/files.md)。
- 默认瘦身连接下，表中 `qrcodes_create_url_jump`、`qrcodes_create_multi_url`、`static_qrcodes_create` 如未在当前工具列表中直出，经 `caoliao_describe_action` + `caoliao_write` 执行同名动作（`arguments` 直接传扁平字段对象）。
- 所有工具入参都包在 `{"request":{...}}` 里，每次写入带一个 `idempotency_key`。
- 交付：一张表列出名称和可打开的链接即可。不下载码图、不做 A4 排版或对照页、不逐个打开核验，除非用户提出。
- 上下文或工作记录里已有这批文件的建码结果时，先告诉用户已有结果，确认需要后再新建，避免重复建码。

## 按场景读取

不在快速通道里的任务，只加载当前任务需要的说明；组合任务可读取多份。

| 用户想做什么 | 说明 |
|---|---|
| 查码、表单记录及后续动态、扫描量、趋势、分布、工作台数据 | [查询与分析](references/query-and-analysis.md) |
| 确认当前连接的组织和可用功能 | [查询与分析](references/query-and-analysis.md) |
| 关键词搜索或按系统场景/行业分类查官方模板库；新建普通码、模板，导入通讯录或设备台账、批量建子码 | [建码](references/create-qrcodes.md) |
| 用分区共用模板（总部下发的标准模板，以前叫组织模板）在某个分区生码 | [用分区共用模板生码](references/create-qrcodes.md#用分区共用模板生码) |
| 用单码模板建码、把一个码存成单码模板 | [用单码模板建码](references/create-qrcodes.md#用单码模板建码) |
| 静态文本/网址码、网址跳转或多链接聚合、独立图片/文件码 | [码类型选择](references/create-qrcodes.md#跳转码静态码图片码与文件码) |
| 产品介绍、宣传展示、图文说明，混排富文本、图片/图集、文件和外链按钮 | [新建展示码](references/create-qrcodes.md#新建图文展示码) |
| 资料包含本地图片、附件 | [文件上传](references/files.md) |
| 按编号匹配照片、整理表格、统一命名 | [本地数据准备](references/local-preparation.md) |
| 不确定 request 包裹或模板查询入口 | [完整入参示例](references/tool-arguments.md) |
| 新建检查表、配置周期、查计划、列出某周期完成/未完成的具体码 | [表单与周期](references/forms-and-cycles.md) |
| 新建培训测验、单选/判断计分表单，查询每次作答成绩与正确答案 | [答题计分](references/quiz.md) |
| 修改或删除已有的码、子码、表单 | [修改](references/create-qrcodes.md#用户要求修改已创建的内容时)、[删除](references/create-qrcodes.md#用户要求删除内容时) |
| 给已建好的码预览标签、下载图片包或 A4 PDF | [标签预览与下载](references/labels.md) |
| 权限不足、部分成功、超时、结果不完整 | [错误与恢复](references/errors.md) |

完整操作示例：[员工通讯录](examples/employee-directory.md)、[设备巡检](examples/equipment-inspection.md)。示例中的 ID 和幂等键占位符须换成本轮真实值，不直接照抄执行。

一物一码优先复用用户已有模板，负责资料、字段和照片匹配；没有合适模板时再选择官方模板或创建基础模板。产品展示优先组织图文叙事，用新建展示码的组件表达主图、卖点和行动入口，不默认把全部内容塞进基础字段。先确认当前 qrcodes_create 的 schema 已包含 components；旧环境缺少该参数时说明限制，不承诺自动替换模板中的非基础组件。

## 减少等待与重复调用

- 支持摘要参数的服务优先使用默认摘要，需要完整定义或字段时再传 detail=full；批量预校验返回 plan_id 后用方案编号提交，详见建码说明。旧环境以实际 schema 为准。
- 一次发现当前场景需要的工具，复用本轮已加载的 schema；不预加载全部工具或所有参考文档。
- 先用列表摘要筛选，再读确实需要的详情。相互独立的只读查询可同时发出，建议每批 3–5 个；依赖上一步 ID 的调用、写入和轮询按业务顺序执行。
- 组织与目标已明确时，不重复查完整权限清单；需要诊断某项能力时，auth_get_context 传 operations。工具存在不等于当前凭证或分区有权限。
- 批量结果已逐项读回字段和永久媒体地址时，不再默认逐码查询完整详情；只对异常项或用户指定的核验对象补查。视觉检查另行抽样，不能声称全部页面已打开。
- 用户没有要码图时不下载；要码图时直接下载成功回执中的 qrcode_image_url，不先查询标签样式或临时安装二维码库。用户要简单打印时才使用随包 A4 HTML；已有样式的标签走原生导出。
- 整理资料和必要确认后再生成建码方案，避免在30分钟有效期内长时间等待；过期按建码说明重新校验，结果未知先查原任务。

## 交付给用户

- 建码：给出名称和可打开的链接，按来源条目对应结果；缺失资料、失败和待完成项分别列明，不将提交成功当作全部完成。
- 表单与周期：说明新建的表单、关联的码、执行频次和时段；批量子码继承模板周期，不承诺为某一批子码单独配置周期。
- 查询与分析：先回答问题，再给关键数字或列表，标明组织、时间范围和数据口径。面向用户使用业务名称，只有定位对象或排错时才展示 ID、工具名和错误码。
- 资料不全时先整理已有内容与缺项；只有必填、匹配歧义或目标不明确等会影响结果的问题才需要用户补充。

## 共同约定

- MCP/API 额度按当前组织主账号的套餐计算，同组织的 OAuth、API key 和 MCP 共用额度。需要查看额度或遇到限额时调用 usage_get（默认瘦身连接下未直出时经 `caoliao_read(action="usage_get")` 执行），以返回的套餐、limit、used、reserved、remaining 和 reset_at 为准；不按客户端名称猜套餐，也不把套餐查询失败时的免费档兜底当作用户实际套餐。

- 组织由连接使用的凭证决定（OAuth 授权时选择的组织，或个人 API Key 创建时所在的组织），不靠请求中的 org_id 切换；使用客户端正常授权入口，不索要网页登录 Cookie 或要求用户导出 OAuth token。权限不足按返回说明处理，不通过其他凭证绕过。
- 客户端使用设备码授权时，引导用户打开客户端提供的验证页面、输入 user_code，并核对应用、组织和权限后自行同意或拒绝；是否采用设备码由客户端决定，不手工拼授权请求或索取 device_code/token。
- 按用户已授权的任务执行。新建场景只创建新资源；修改是单独操作，仅在用户明确要求时使用，默认只能改带 AI 标记（AI 通过 MCP 生成）的内容；删除同样仅在用户明确要求时使用，必须先预览并取得用户同意，流程见 create-qrcodes，不为完成新建任务改动已有内容。
- 名称用于沟通，ID 用于调用。同名对象先确认；所有资源 ID 来自查询或创建响应。普通码 qrcode_id、短码 coding、模板母码 template_id、填写表单 form_id 不能混用。
- MCP 新建码、上传及周期工具使用 `{"request": {...}}`，成功响应为 `{"data": {...}}`；旧浏览工具可能返回 `{code:0,data:...}`，语义分析工具返回 `{data,notes?,next_actions?}`。以实际 schema 和响应为准，不把整个响应当下一步参数。
- 创建返回 ID、HTTP 成功或任务 succeeded 都不等于所有业务步骤完成。检查 status、errors、逐项结果和截断信息；未知结果保留原 ID、原请求和幂等键，按错误说明恢复。
- 本地上传三步完成：`assets_request_upload` 用 files 一次申请，执行返回的上传命令，输出 200 后直接用 file_key 建码；不逐个查询状态，不手抄签名地址。文件多或分散时用随包 scripts/upload_file.py（或 .cjs）的 `--batch`，具体见文件上传说明。
- 精确数据来自工具，不用记录样本外推总体。读取 notes、范围限制及分页；没有数据与查询失败分别说明。输出仅保留用户任务所需信息，不输出凭证、签名上传信息或无关个人资料。

## 权限

凭证分只读、读写、完全三档，实际生效的是凭证档位和组织最高权限中较低的一个。正常建码和查询不需要先查权限；遇到权限不足、要修改人工创建的内容或要删除时，再看[权限速查](references/errors.md#权限速查)。档位不够时告诉用户重新授权或新建更高档位的个人 API Key，不换凭证绕过。
