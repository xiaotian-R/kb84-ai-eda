# 后台工具与接口

以下 PowerShell 命令均在解压包根目录执行。工具使用 Python 标准库。嘉立创 EDA 专业版桌面客户端需支持后台打开和调用脚本。工具通过本机 CLI 访问新会话，不需要另装桥接插件。

## 1. 检查环境并创建空工程

~~~powershell
$env:PYTHONUTF8 = '1'
$tools = '.\03_工具与接口'
$cli = "$tools\eda.py"
python -B $cli info
if ($LASTEXITCODE -ne 0) { throw '检查客户端安装位置和 CLI 版本' }
python -B $cli init '.\work\design'
if ($LASTEXITCODE -ne 0) { throw '打开或重开失败，请检查提示' }
$project = (Get-Item -LiteralPath '.\work\design\design.eprj3').FullName
~~~

`init` 只接受尚不存在的目录。工具生成本地空索引，在后台等待客户端建立空白图页和 PCB，保存并关闭。重开时逐项比对文档标识和板关联。初始空白页只是绘图起点，可按设计增加图页。已有工程请跳过 `init`，将 `$project` 指向入口文件。

非默认安装可在 `eda.py` 子命令前指定 `--exe`。查询本机 API 时以安装版本为准，先看 [CLI 文档](https://prodocs.lceda.cn/cn/api/guide/cli.html) 与[扩展 API](https://prodocs.lceda.cn/api/reference/pro-api.html)。下面的 `$app` 以默认安装位置为例。

~~~powershell
$app = Join-Path $env:LOCALAPPDATA 'Programs\lceda-pro\lceda-pro.exe'
& $app --help
& $app open --help
& $app invoke --help
& $app doc api --class-name DMT_Schematic --method-name createSchematicPage
~~~

**空工程的检查范围**　`init` 检查保存、重开和文档关联。可另用以下命令检查单个源文件的格式，查看返回值中的 `value.ok` 和 `value.problems`。

~~~powershell
$boardFile = (Get-ChildItem -LiteralPath '.\work\design\pcb' -Filter '*.epcb2' -File | Select-Object -First 1).FullName
& $app format validate --file $boardFile
~~~

在 4.1.128 的空工程测试中，客户端保存的 PCB 能正常重开。严格格式检查报告 1 条缺少 `PREFERENCE.preferenceConfig` 和 4 条缺少 `PRIMITIVE.display`。这五项涉及偏好和可见性。追加 `--lenient true` 可对照警告级别，原文件保持不变。请单独排查其他报告项，电气 DRC 和飞线仍按第 5 步执行。

## 2. 查官方器件和国内库存

~~~powershell
python -B $cli parts $project
python -B "$tools\stock.py"
~~~

- `parts` 默认按需求中的三组 C 编号和原厂型号精确匹配，确认符号和封装源数据可以读取，输出库绑定信息。查其他型号时在工程路径后追加一个或多个 `C编号=型号` 参数。候选料可先用 `eda.lib_Device.search` 搜索，再按厂家手册确认引脚与封装。
- `stock.py` 默认按一块板、零预留查询三款器件。按本次完整选型整理 `work/parts.csv` 后，用 `python -B "$tools\stock.py" --csv .\work\parts.csv` 复查。板数和预留量按订单填写。见[库存核对](库存核对.md)。库存查询不会锁料，客供可接收性另行确认。

## 3. 用设计表生成绘图脚本

AI 在 `work/` 编写本次设计所需的 JavaScript。`run` 会打开指定工程，核对图页和 PCB 标识，再执行指定的可信脚本。脚本运行在编辑器内，可读取 `__CLI__.args.sheets` 和 `__CLI__.args.pcb`。按需打开目标文档和等待加载，明确保存改动，用 `return` 返回检查结果，异常用 `throw` 说明原因。

下面是一个可直接执行的只读例子。实际绘图请另写脚本。

~~~powershell
'return {sheetCount:__CLI__.args.sheets.length, pcb:__CLI__.args.pcb};' |
  Set-Content -LiteralPath '.\work\inspect.js' -Encoding ascii
python -B $cli run $project '.\work\inspect.js'
~~~

| 操作 | 先查本机方法签名 |
| --- | --- |
| 打开并等待目标图页 | `dmt_EditorControl.openDocument`、`waitForDocumentReady` |
| 放置官方器件和接线 | `sch_PrimitiveComponent.create`、`getAllPinsByPrimitiveId`、`sch_PrimitiveWire.create` |
| 保存原理图并同步至 PCB | `sch_Document.save`、`pcb_Document.importChanges` |
| 布局和布线 | `pcb_PrimitiveComponent.modify`、`pcb_PrimitiveLine.create`、`pcb_PrimitiveVia.create` |
| 重铺与保存 | `pcb_PrimitivePour.rebuildAllCopperRegions`、`pcb_Document.save` |

按 API 实际单位转换坐标。放置器件后读取引脚和焊盘，避免用符号外框或封装原点推算端点。对每次写入检查业务返回值。若调用超时，先查工程状态，避免重复写入。可用 `& $app doc api --search 关键词` 查询不同版本中的方法。

## 4. 逐脚核对

先由本次电路方案生成 `work/design.csv`。绘图后和 PCB 同步后分别执行对应命令。`pins` 读取原生网表中的编号脚，空网名记为 `NC`。仍须人工或通过绘图脚本确认这些脚确实应悬空。详见[网表核对](网表核对.md)。

~~~powershell
python -B $cli pins $project sch .\work\schematic.csv
python -B "$tools\compare_nets.py" .\work\design.csv .\work\schematic.csv
# 完成 PCB 同步后再执行以下两行
python -B $cli pins $project pcb .\work\pcb.csv
python -B "$tools\compare_nets.py" .\work\design.csv .\work\schematic.csv .\work\pcb.csv
~~~

## 5. 检查副本并导出

~~~powershell
python -B "$tools\check_project.py" --project $project --out .\work\audit-01 --repour
if ($LASTEXITCODE -ne 0) { throw '检查未通过，请先核对报告' }
python -B "$tools\export_board.py" --audit .\work\audit-01 --out .\work\build
if ($LASTEXITCODE -ne 0) { throw '请核对导出错误和实际输出文件' }
~~~

[工程检查](工程检查.md)在副本上重铺，重开后检查网表、DRC 和飞线。[制造导出](制造导出.md)核对副本指纹后再导出。同名输出已存在时，请改用新路径。两个工具均可在参数末尾追加 `--exe`。

工具只检查列明的项目。真实载流、铜面几何、装配可行性和样板功能需独立验证。本机客户端缺少接口时记录具体缺项和工具返回值，不把未执行的检查写成通过。
