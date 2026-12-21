# WPS 文字加载项的安装与排查

此版 Skill 为 1.0.2，WPS 登记目录继续使用 `ReviewBridge_1.0.0`。已安装 1.0.0 或 1.0.1 原版的用户可直接打开符合格式的文件对。升级后可使用动态参考文件名、只提意见显示和旧版缺对照页的有限恢复。当输入没有样本原页时，参考页签自动隐藏。新老插件不会在 WPS 注册两份。

## 安装或修复

适用于允许本地 JS 加载项的 Windows 桌面 WPS 文字。导入 Skill 和安装 WPS 侧栏分开进行。安装器只用 Python 标准库，以下命令从解压后的 `doc-review-bridge` 目录执行。只需要处理 DOCX 或离线审阅页时可跳过安装。

1. **先检查，再预览。** 两条命令都不会写 WPS 配置。可在 WPS 打开时检查。

```powershell
python scripts/wps_addin.py check
python scripts/wps_addin.py install
```

2. 查看 `registration`、`payload` 和 `processes`。预览的 `action` 为 `install` 时将首次安装，`repair` 时将修复旧登记或补足缺项。预览为 `upgrade` 时，仅在七个文件与旧版完全一致的情况下替换侧栏，保留原页以备回滚。已有七个文件与发行件一致时，`reuse_files` 为 true。版本不同、同名多项、已有定制文件或未知注册方式时，保留现场核对。
3. **改配置前先保存文档并正常退出 WPS**，检查托盘和后台。不同版本的 WPS 可能共用同一份用户配置。即使主窗口已关，`wps.exe`、`wpscloudsvr.exe` 或 `ksolaunch.exe` 也可能仍在运行，退出时可能回写配置。运行 `check` 确认上述进程已经退出。脚本只读进程列表。请勿强制结束承载未保存工作的进程。
4. 在用户已同意安装或修复的前提下执行以下命令，保留返回的 `rollback` 回执名。检测不到进程状态或写入前检测到进程重新出现时会停止。

```powershell
python scripts/wps_addin.py install --apply
```

5. **重新打开 WPS 验收。** 在 WPS 中打开一份配好索引的 DOCX，稍候再执行 `check`。检查“文档校审”页签，点“查看依据”，在编号框输入 R001 并回车。看到正文、修改对照和对应依据后，在副本里试着回复批注、保存、重新打开。若 WPS 提示信任或组织策略限制，按本机规定处理。

## 快速定位

| 观察结果 | 下一步 |
| --- | --- |
| `payload=upgradeable` | 旧版文件可原位更新，先预览安装，正常退出宿主后再写入 |
| `registration=legacy` | 识别出 v1.0.0 安装器写入的空地址登记。按上方步骤预览和修复，无须先卸载 |
| `registration=absent` | 确认安装和启动 WPS 使用的是同一 Windows 用户，再预览注册 |
| `registration=local` 且 `payload=match` | 登记和文件一致，继续核验加载状态 |
| `duplicate / foreign / custom / invalid_xml` | 检查同名项、不同版本、企业部署或损坏的 XML。不要覆盖其他加载项 |
| `runtime=load_recorded` | WPS 曾记录这个目录已启用并加载。需要再看本次窗口和侧栏 |
| `unknown / path_unconfirmed / unreadable` | 未取得明确加载记录。核对运行的 WPS 版本、当前用户、目录、后台进程及首次信任提示 |
| `disabled` | 在 WPS 加载项管理中核实启用与信任状态 |
| `not_loaded` 或有加载记录但没有页签 | 核查 `ribbon.xml`、当前组件是否为 WPS 文字、是否启用了该加载项 |
| 页签出现，侧栏没有内容 | 确认打开的是已保存 DOCX，配套 HTML 版本相同、文件名未改、在同一目录。点“重新匹配” |

## 登记格式与边界

加载项位于 [assets/wps](../assets/wps)。安装器只操作当前用户 `%APPDATA%\Kingsoft\wps\jsaddons` 下的版本目录和 `publish.xml`，在相邻目录保存回执。保留同一配置中的其他条目。针对实测的本地离线方式，使用以下登记项。

```xml
<jsplugins>
  <jsplugin name="ReviewBridge" enable="enable_dev" url="file://" type="wps" version="1.0.0" />
</jsplugins>
```

一台同时安装 12.1.0.30321 和 12.1.0.29690 的 Windows 机器在普通用户权限下，使用上面的组合并退出后台后，成功打开了页签和 R001 侧栏。该结果适用于这次环境和操作组合。其他版本或企业策略需分别检查。此流程不更改程序安装目录、`oem.ini`、信任设置、授权缓存或端口。诊断只读取 `authaddin.json` 中与当前组件名和目录相符的启用及加载标志。缺少记录时结论为未知。

## 回滚

把下方的 RECEIPT 换成原回执名。先预览，再经用户授权并退出 WPS 后执行。新安装会保存撤回的目录。修复时复用的旧目录仍保留，配置恢复到修复前的内容。登记或文件随后又有改动时，脚本拒绝覆盖。回执可能包含其他加载项设置，仅在原机保存。

```powershell
python scripts/wps_addin.py rollback --receipt RECEIPT
python scripts/wps_addin.py rollback --receipt RECEIPT --apply
```

## 同事收件后

1. 拿到 HTML 可以单独在浏览器打开。WPS 联动还需要同版带编号批注的 DOCX，放同一文件夹，文件名不改。插件只解析配套数据，不加载外部 PDF。
2. 出现“引用页或对照段缺失”时，请发件方对未编辑交付对执行 `receive`。核对未通过就用同版生成器按原编号重新生成对照页，避免手改网页。老格式只有在定位、对照块和批注说明能相互核对时才可恢复缺失的展示对照。缺失的图片或错误的高亮不能靠改名修复。
3. 页签按实际参考文件名显示。名称过长时悬停查看全名。引文默认折叠，可直接点对应页码。切换文档后若仍显示旧页，点“重新匹配”。更新插件后请正常重开 WPS。

## 审阅与回传

把同一稿的 DOCX 和以“_交互审阅.html”结尾的配套页放在同一文件夹。侧栏可按批注或光标跟随、切换依据、查看参考页，左边缘左右拖动调宽。使用 WPS 原生批注、回复、修订和接受或拒绝操作，保存交付副本。没有侧栏的同事可直接编辑 DOCX，另开可信的离线 HTML 查出处。

生成双页样稿需要安装 PDF 依赖。以下示例会在新目录生成一对交付文件，保留 issue 内的基线。打开 reviewer 下的 DOCX，R001 应能切换两张高亮的依据页。

```powershell
python -m pip install -r scripts/requirements-pdf.txt
python scripts/demo.py demo-wps --pdf
```

选中定位会移动光标。插件读取当前文档、原生批注、选区、同目录索引和本地插件存储。导入页只解析约定数据和内嵌图片。没有独立网络服务或内置模型。交付页可能包含整页原文，反馈可能包含姓名和批注，请按原资料权限使用。
