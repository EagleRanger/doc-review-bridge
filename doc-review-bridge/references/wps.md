# WPS 文字适配

## 直接使用

把同一稿的 DOCX 和以“_交互审阅.html”结尾的配套页放在同一文件夹，保持原文件名。在 WPS 文字打开 DOCX，选择“文档校审 → 查看依据”。编号框输入 R001 或 1 后回车可跳转。侧栏中可从正文、批注定位，切换原改对照、修改依据和参考文件。多页依据逐个点击对应页。侧栏左边缘左右拖动调宽，双击恢复。

使用 WPS 自带的插入批注、回复、修订、接受和拒绝，编辑结束后保存交付副本。没有侧栏的审阅人可以照常编辑 DOCX，另开配套 HTML 查依据。若打开了另一稿，选“重新匹配”。同名误配时先还原文件配对，校对项目、版本和编号，不要关闭版本检查。

## 安装与恢复

Skill 和 WPS 加载项分别安装。仅做审阅文件时无需登记插件。加载项文件在 [assets/wps](../assets/wps)，采用独立名字 ReviewBridge，包含功能区、侧栏、脚本与两枚 SVG。支持的部署环境取决于 Windows 桌面 WPS 的本地 JS 加载项能力及组织策略。其他环境采用文件交换。没有要求修改 WPS 配置时，仅检查文件或预览。

```powershell
python scripts/wps_addin.py check
python scripts/wps_addin.py install
```

获得当前用户安装授权、确认 WPS 已正常退出后，才执行实际登记。若有组织统一部署机制，先按组织批准方式部署，不绕过信任策略或修改安全设置。

```powershell
python scripts/wps_addin.py install --apply
```

脚本登记当前用户 Kingsoft/wps/jsaddons 的 publish.xml 和独立版本目录。已有同名项会停止，其他加载项保持原样。保留输出中的 rollback 回执名。登记完成后重开 WPS，用演示件检查“文档校审”页签、R001 双页高亮、定位正文、回复批注和保存回读。登记成功只表示文件已写入，须实机核对该版本是否实际加载。

需要撤回本次登记时，先用回执名预览，在用户授权恢复且 WPS 已退出后执行第二行。若配置或插件已有后续改动会停止，以免覆盖新设置。

```powershell
python scripts/wps_addin.py rollback --receipt RECEIPT
python scripts/wps_addin.py rollback --receipt RECEIPT --apply
```

加载项使用 WPS 提供的当前文档、批注、选区、任务窗格、同目录文件读取及本地插件存储。选中定位会移动光标。传入 HTML 仅读取规定的 JSON 和内嵌图片，独立打开 HTML 时只打开可信来源。没有后台网络服务、内置模型、账户或自动上传功能。素材包含整页内容，回传 JSON 可能包含审阅人姓名和批注。
