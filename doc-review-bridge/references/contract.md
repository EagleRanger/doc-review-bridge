# 文档平台与模型的交换格式

## 可直接使用的接口

| 环境 | 操作 | 交付与边界 |
| --- | --- | --- |
| 能读取 SKILL.md 并运行 Python 的智能体 | 按入口整理证据，写计划，运行命令 | 由调用方提供模型，脚本不保存密钥 |
| 支持原生修订和批注的 DOCX 编辑器 | 打开交付副本，回复或直接编辑并保存 | 原生功能由宿主提供。导入导出是否保留批注链、修订和锚点需用该宿主试一轮 |
| WPS 文字桌面版 | 按 [适配说明](wps.md) 加载侧栏 | 读同目录索引，按编号、批注和光标联动 |
| 支持本地脚本的浏览器 | 打开审阅 HTML，可在文件地址末尾加 `#R001` | 离线查看、查找、切换依据、放大原页。编辑和决定留在 DOCX |
| 屏蔽脚本的知识库或聊天平台 | `python scripts/review.py markdown issue-v1 review.md` | 可读对照，不能回写文档 |
| 工作流、网页系统或后端 | 调用本地 Python 子进程，消费 `review.json` 与反馈 JSON | 用版本 ID 加 R 编号关联，原始文档由调用方按权限保管 |

云端编辑器、独立 Word 功能区和在线协作套件需要对应原生适配。文件交换不等于已有这些平台的原生插件。禁止把尚未核实的回传内容直接作为下一轮模型指令。

## 收件及只提意见

新机器先解压完整目录，按 [校审生成规范](workflow.md) 选择入口。运行 `python scripts/review.py receive "资料移交_校核建议.docx"` 可直接核同目录文件对。加 `--out items.json` 后，另一智能体可从 items 读取 code、paragraph、title、basis、old、reason、suggestion 或 new、evidence 及 reference_page。evidence 中 page 是 PDF 物理页，label 是展示页码，quotes 是本页引文列表。输入文档有人工改动时，使用原始交付对和回传副本执行 collect-pair。

**只提意见的计划**　由 `python scripts/demo.py sample --audit --pdf` 生成可直接运行的完整示例。下例展示单条意见的字段。带 review_only 的计划只允许 audit 使用，拒绝作为修订直接写进正文。

```json
{
  "schema": "review-plan/1",
  "review_only": true,
  "input_sha256": "填写本次 inspect 返回的 sha256",
  "title": "资料移交",
  "version": "校核建议",
  "changes": [{
    "code": "R001",
    "paragraph": 2,
    "old": "签约后五天",
    "title": "交付期限写短了",
    "basis": "需改",
    "reason": "本段写五天，交付要求和进度安排均按工作日计算。",
    "suggestion": "将“五天”改成“七个工作日”。",
    "evidence": [
      {"page": 1, "quote": "应于签约后七个工作日内移交资料。"},
      {"page": 2, "quote": "资料移交期限为七个工作日。"}
    ],
    "reference_page": 1
  }]
}
```

`audit` 以当前可见文字 old 唯一命中，按段加原生批注。只给出建议时不要填写 new。脚本内部保持旧版侧栏所需的每个定位一组对照，reviewOnly 为 true 时右侧文字是一条建议。reference_page 只在有外部样本时填写。需要真实替换时另写下面的修订计划，不将建议说明直接填入正文。

## 修订计划

示例用 `python scripts/demo.py demo --pdf` 生成。可直接阅读 demo/plan.json 和 demo/issue/review.json。用 `inspect` 取得原件 SHA-256、主体段号、显示文本 text、还原文本 original 和批注锚点。段号从 1 开始，包括表格内段落，需按此输出定位。示例中的哈希需换成对应原件实值。

```json
{
  "schema": "review-plan/1",
  "title": "资料移交",
  "version": "第一稿",
  "author": "文档校审",
  "input_sha256": "从 inspection.json 复制 sha256",
  "changes": [
    {
      "code": "R001",
      "paragraph": 2,
      "title": "核对交付期限",
      "old": "签约后五天",
      "new": "签约后七个工作日",
      "basis": "按交付要求替换",
      "reason": "原稿写五天。交付条款规定七个工作日，进度表也采用同一口径。",
      "evidence": [
        {"page": 1, "quote": "应于签约后七个工作日内移交资料。"},
        {"page": 2, "quote": "资料移交期限为七个工作日。"}
      ],
      "reference_page": 1
    }
  ]
}
```

- 编号为大写 R 加 3 到 5 位数字，单稿唯一且沿用到下一轮。每条对应一个修改位置，一个段落可有多条互不重叠的修改。标题、版本会组成文件名。
- old 是显示正文中唯一出现的连续原句，包含原标点。new 为空字符串表示删除，与 old 相同表示原句保留并挂批注。插入时选择相邻原词作锚点，把它保留在 new 中再添字。长段只圈必要的文字。插入文字沿用首个选中字符的样式。混合格式、内容控件、图片和复杂表格优先原生处理。
- basis 填来源类型，reason 写清原因。非 PDF 依据在此写文件名、章节或对应意见。不要为语言调整虚挂招标页。evidence 可以省略，列出时需要 `--source`。reference_page 指 `--reference` 提供的参考 PDF 的页序，省略时仍可看原文对照。
- 每个 page 取 PDF 物理页序，从 1 开始。label 可写“印刷第 4 页”，同页使用同一标签。quote 去空白后须在该页唯一命中。跨页逐页写，重复同页可标多段。整份文档共用一份依据 PDF 和一份参考 PDF。来源有多份时可分批，或使用已确认的合并本并在 label 写原文件名和印刷页。
- 扫描页或特殊排版先看图核对原句，再填 `{"page":2,"quote":"核过的逐字转录","verified":true,"boxes":[[0.1,0.28,0.84,0.33]]}`。坐标按显示页左上为原点，依次为左、上、右、下，范围 0 到 1。手填框会跳过自动定位，须人工核图。
- build 要求常规未加密 DOCX。涉及数字签名、宏、受保护的编辑范围或外部链接时，先在受控环境确认可用的工作副本。脚本不处理宏和签章。更动表格结构、整段增删、页眉页脚、复杂对象和格式修订用原生工具处理。

## 既有稿与后续修订

有原生批注的既有稿可运行 `python scripts/review.py bind reviewed.docx plan.json issue-v2 --source source.pdf`。保留文档字节，输入哈希取 reviewed.docx。每项的批注以 `R001 来源｜说明` 开头，编号唯一，段号与该批注锚点对应。old、new 分别取该段完整 original、text，依据说明要与原批注一致。只传入需在此轮展示的组。旧索引若有跨段分组，保留旧版用于查前情。

混合出稿时用 build。将要沿用的已有项按 bind 的要求填好并标 `"existing": true`，追加新编号及新的可编辑选区。已有插入修订内需要再次改字时，在审阅副本用宿主精确处理，再 inspect、bind，不自动接受旧修订。禁止用原始模板覆盖已有手改。

## 交付与回传

执行命令成功返回单个 JSON 摘要，非零退出时读取错误并核查输入。输出放全新目录或新文件，默认不覆盖。

- issue-v1 是内部基线，保留出稿 DOCX、同名配套 HTML 和 review.json。交付用 handoff 复制前两项，接收方编辑副本。HTML 内嵌涉及的 PDF 整页和对照文字，应与原文档同等保护。仅向获授权的实际接收方提供材料。
- review.json 的 schema 为 `review-bridge/1`。用 id 识别版本，trackedName 与 hashes.tracked 识别基线。changes 含 code、paragraph、old、new、basis、reason、comment、evidence 等。evidence 每项给出 page、label、quote、boxes、method。外部程序直接读 JSON，页序从 1 开始。HTML 内部兼容字段供插件使用。
- `python scripts/review.py collect issue-v1 returned.docx feedback.json` 输出 `review-feedback/1`。只有原始交付文件对时，运行 `python scripts/review.py collect-pair baseline.docx companion.html returned.docx feedback.json`。兼容旧版带 R 编号的索引，按旧页签标签返回页码。只解析内嵌数据，不运行导入页脚本。哈希用于检查版本，不能证明作者身份。
- 按 review_id、原件校验、当前校验记录版本。先看统计、配对情况和新增批注与回复。关联优先回复链，同段仅供定位。依据批注内的修改、已解决的依据、原依据缺失或改名、正文显示差异、还原修订后差异、其他区域变化和图像资源变化分别核实。旧意见按作者、时间和原文去重。宿主改名、批注扁平化或清除作者信息会影响匹配。
- 文本投影主要反映文字插入和删除。页码、纯格式、空段、浮动图、脚注等要结合原生稿核查。未配对或同段多项时，结合上下文重新定位，不能凭编号猜改。
