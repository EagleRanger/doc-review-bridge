# AI 文档校审助手 · Doc Review Bridge

## v1.0.3 更新

同一份标书多次改稿后，先核对清稿和修订稿是否配套。接受修订应回到清稿，拒绝修订应回到母本。把批注定位到原段落，再核目录页码、表图和误留的标记。这次只更新校审方法，侧栏和安装逻辑保持原样。

让 AI 把每项修改的依据放到文档旁边。审阅人继续在 WPS 里回复批注、改字、接受或拒绝修订。保存后，AI 可以区分本轮意见、既有反馈和正文手改，再接着修订。

[下载 v1.0.3 安装包](https://github.com/EagleRanger/doc-review-bridge/releases/download/v1.0.3/doc-review-bridge.zip) · [使用说明](doc-review-bridge/SKILL.md) · [生成与接手](doc-review-bridge/references/workflow.md) · [WPS 侧栏](doc-review-bridge/references/wps.md) · [字段与示例](doc-review-bridge/references/contract.md)

## 第一次接手

安装同一版本的 Skill、脚本和模板。接手文档用 `python scripts/review.py receive "送核文件.docx"`，可加 `--out items.json` 让自己的 AI 逐条查看。自行生成只提意见的文件对用 `audit`，需要真实文字修订时用 `build`。两种流程均可用 `--pair-only` 只交 DOCX 与 HTML。浏览器可单独打开网页，在 WPS 里定位正文则要同版 DOCX。

## 安装或修复 WPS 侧栏

v1.0.2 安装预览显示 `upgrade` 时会更新未经修改的官方旧版侧栏，保留原注册及回滚回执。未安装插件的用户也能在 DOCX 中用原生批注协作。

解压后在 `doc-review-bridge` 文件夹里运行以下命令。检查和预览均为只读。

```powershell
python scripts/wps_addin.py check
python scripts/wps_addin.py install
```

若显示 `registration=legacy`，可直接修复旧版的空地址登记。保存工作并正常退出 WPS，确认后台进程已退出后，运行 `python scripts/wps_addin.py install --apply`，保留回滚回执。重开 WPS，再运行 `check` 并用下方示例检查 R001。安装器不强制结束进程，不修改程序安装目录或信任设置。

[WPS 官方部署方式说明](https://open.wps.cn/documents/app-integration-dev/wps365/client/wpsoffice/wps-integration-mode/wps-addin-development/wps-addin-development-instructions)介绍了 publish.xml 机制。本包的离线登记组合依据 Windows WPS 实机反馈，使用时仍需核对当前版本与组织策略。详见 [状态码与回滚](doc-review-bridge/references/wps.md)。

## 先看一条修改

示例原文是“交付期限为签约后五天”。AI 按交付条款修改为“交付期限为签约后七个工作日”，并生成 R001 批注。点开 R001，分别查看交付条款和进度安排两页的高亮原句。可以直接在 DOCX 中回复“请补充接收人信息”，也可以修改正文后保存。

## 快速试用

下载并解压发布附件，或从本仓库取出 [doc-review-bridge](doc-review-bridge) 文件夹。将整个文件夹交给支持 Skill 的智能体，入口为 `SKILL.md`。也可直接在该文件夹内使用命令行。建议在独立的 Python 3.10 或更高版本环境中运行。

```sh
python -m pip install -r scripts/requirements-pdf.txt
python scripts/demo.py demo --pdf
```

打开 `demo/reviewer` 里的 DOCX 和离线 HTML，点击 R001。保留 `demo/issue` 作为原始出稿记录。把审阅过的 DOCX 另存为 `returned.docx`，执行以下命令提取意见。

```sh
python scripts/review.py collect demo/issue returned.docx feedback.json
```

只需文字校对时，安装 `scripts/requirements.txt` 并运行 `python scripts/demo.py demo-text`。每次选用新的输出目录。真实文档由所选 AI 根据实际材料编写修改计划，随包脚本负责生成文件和核对结果。

## 选择工作方式

- **WPS 文字**　可选安装 ReviewBridge 侧栏。用原生批注定位正文，查看改前改后和依据原页。Skill 导入和加载项登记分开，安装前请看 [环境、安装及回滚](doc-review-bridge/references/wps.md)。
- **其他 DOCX 编辑器**　使用原生修订和批注，配合离线 HTML 查阅依据。请先用虚构样例确认编辑器保存后能保留修订和批注。
- **智能体和自有平台**　通过 Python 命令、JSON 或 Markdown 传递对照及反馈。其他平台的原生侧栏需要分别适配。

## 数据与适用范围

审阅页可能包含引用来源的整页内容。回传结果可能包含审阅人姓名、原文和修改意见。只向有权查看材料的人交付。随包工具不调用网络模型，实际模型和资料处理方式由所用宿主决定。

自动编辑适用于可唯一定位的普通文字。跨域、书签、旧修订、图片等复杂内容请在副本里用原生编辑器处理，再按说明绑定索引。命中引文后仍需核实其含义。受限环境须允许在输出目录的父目录创建并访问临时子目录。新电脑的加载项界面与其他办公平台的导入导出需在对应环境确认。

## 许可

本版本未附独立开源许可证。外部依赖按各自许可提供。

## English

Doc Review Bridge pairs native DOCX revisions and comments with a local side-by-side viewer and page-level PDF evidence. A reviewer edits the document directly. The assistant reads the saved copy against the issued baseline to identify feedback and text changes. Use the demo above to try it without any private files. WPS integration is optional. The command line also produces JSON and Markdown for other tools.
