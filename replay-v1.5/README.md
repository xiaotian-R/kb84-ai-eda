# 在新会话中复现 KB84

这份实验包可以独立解压。它冻结了 V1.5 的引脚连接、商城选型、机械位置和摆位，留给 AI 完成原理图绘制、布线和检查。它不含可编辑工程、现成走线、库快照或厂商手册。

| 想做什么 | 需要什么 | 已有证据 |
|---|---|---|
| 先看硬件数据是否自洽 | 本目录与 Python 3.10+ | 可离线逐项检查 |
| [A · 让 AI 独立建板](#independent) | 本目录、能执行命令的新会话、嘉立创EDA 专业版及官方器件库 | 提供输入、步骤和验收程序。尚未在全新会话端到端跑完 |
| [B · 重放原工程](#replay) | 本目录、V1.5 文件夹式工程、Windows 及支持无界面调用的客户端 | 2026-12-07 对原版副本完成重铺、回读、DRC 和制造导出 |

## 先跑一次离线检查

以下命令均在本 README 所在目录执行。把整个文件夹解压后再运行，保留文件编码和换行符。此步骤只用 Python 标准库，无需登录或启动 EDA。

~~~powershell
python -X utf8 -B tools/check_inputs.py
~~~

正常结果会包含两行 `PASS`。检查器逐项对照 [逐脚连接](inputs/全板逐脚连接.csv)、[键位与灯号](inputs/84键_坐标矩阵灯链.csv)、[选型](inputs/商城选型基线.csv)、摆位、孔系、页面和 [电气基准](tools/v15-electrical.json)，同时核对三个原生复核文件的 SHA-256。

~~~text
PASS  7 pages, 393 components, 28 SKUs, 1054 numbered pins, 222 nets, 13 NC
PASS  84 switch paths, 12 unused positions, 420 switch holes, 2 x 42 LEDs
~~~

**用右方向键走一遍。** 在键位表中找 `SW84`。轴心是 (300.875, 124.775) mm，底面轴座的封装原点是 (300.240, 120.965) mm。扫描路径为 `COL15 → SW84 → D84 → ROW5`。该位置使用 `LED75` 和 `C375`，在 B 链的索引为 32，从 0 起算。只靠开关编号推导灯号会点错灯。检查器会对 84 键逐一执行这类交叉核对。每键五孔中有两孔随轴座封装导入，另外三孔由 PCB 建立。

<a id="independent"></a>

## A · 让 AI 独立建板

用 Codex 新建一个工作区，只向它提供本目录。若从完整仓库开始，先把本目录单独复制出去。这样模型在设计过程中看不到已发布的 PCB。保留 [设计任务书](inputs/设计任务书.md) 和 [13 项布板约束](inputs/13项布板约束.md) 原文，要求所有新文件存到 `work/`。记录当次模型设置、客户端版本和实际工具调用。不同会话的设计顺序和走线路径可能不同。

### 可复制到新会话的提示词

~~~text
请根据 inputs/设计任务书.md 和 inputs/13项布板约束.md，用嘉立创EDA 专业版
独立新建 KB84 文件夹式工程，完成七页原理图、四层 PCB 和制造数据。
先运行 python -X utf8 -B tools/check_inputs.py。只读本包的设计输入和验证工具，
不查找已有 KB84 工程、Gerber 或历史设计脚本。可查询官方器件库、数据手册和
本机 CLI 帮助。仅操作本次新建的无界面会话，保存输出到 work/design-01/。

先验证第 13 项。逐个复核商城 C 编号、原厂型号、库符号、原封装和装配库存。
只允许 U1 客供。确实缺料时单列候选和影响，保留不可核实的项目，不静默换料。
先用 SW84、D84、LED75、C375 走通坐标和引脚映射，再生成全板。页内画实体导线，
仅跨页使用端口或网络标签。核对原生网表后再导入 PCB。按表摆位并检查底面镜像，
独立布线、重铺并保存，重新打开副本验收。保留本次编写的脚本与中间工程。

每个阶段记录输入、实际执行的命令、原生回读结果、失败项与修订。
最后给出逐脚差异、DRC 和飞线、实铜检查、BOM/CPL 及 Gerber 核验结果。
如果环境无法执行其中一步，注明缺失的能力和未验证项，不引用历史结果充当新数据。
冻结本次工程及文件摘要后再与发布版对照。无需下单、烧录或对外发布。
~~~

### 在哪一步让 EDA 回读

| 阶段 | AI 的任务 | 留给下一步的证据 |
|---|---|---|
| 选型 | 对照 28 个 SKU 查询实际 C 编号、官方封装、引脚顺序和当前供货情况。商城表中的数量是历史快照 | 逐料号的查询时间、库版本、可配数量和缺料清单 |
| 原理图 | 由 [页面分配](inputs/矩阵与页面.json) 与 [U1 引脚](inputs/U1引脚分配.csv) 生成七页。检查 R204 的 D+ 到 PA12、R205 的 D− 到 PA11 | 原生网表中逐网的位号和脚号集合、NC 清单及原理图 DRC |
| 摆位 | 从原理图同步 PCB。读取 [板框与机械约束](inputs/板框与机械约束.json)、[轴位孔系](inputs/轴位孔系.csv)、[393 件摆位](inputs/393件_摆位约束.csv) 与 [原生规则](inputs/原生规则配置.json) | 316 × 140 mm、R3、四个实际铜层、393 个位号、8 个安装孔、16 个稳定器孔和 420 个轴位孔的核对记录 |
| 布线 | 优先安排 USB 差分对、晶振与供电。随后安排灯链、调试口和行列信号。检查 L2 的地参考及 L3 的灯电源铜岛 | 重铺前后工程副本、保存后的铜面、飞线与 PCB DRC，逐条说明 13 项约束 |
| 制造 | 核对导出的全板 BOM 和 CPL，再区分 391 件贴片件与 J2、J3 两个通孔件 | 含客供 U1 的贴片清单、贴装坐标、Gerber、钻孔及未完成的实物检查 |

开始前用 `lceda-pro.exe --help` 查看安装版本支持的命令。原工程的自动化方式是用 `open --headless --path` 打开指定工程，用 `invoke --session … --ext-uuid eda --code-file …` 执行脚本。原理图同步到板时，先核对当前 PCB 和原理图的标识再调用 `eda.pcb_Document.importChanges(schematicUuid, true)`。不同版本需要核对本机帮助及接口返回值。验证脚本只负责检查。新会话仍需编写建图、摆位及布线程序。

独立工程若维持七页、一块 PCB、相同位号、料号和网络命名，可将下面的 `$entry` 指向新建工程，直接从原生复核步骤开始。对照器允许形如 `$4N1` 的自动网号改变，仍会比较该网的全体引脚。改料或更改具名网络会产生差异，需要单独审核。新布局应按物理约束验收，不能要求走线文件哈希或 Gerber 几何与原版相同。

<a id="replay"></a>

## B · 重放原工程

### 1. 确认打开的是哪一份工程

以下命令假定本目录旁有仓库中的 `hardware/` 和 `manufacturing/`。单独下载实验包时需另取 V1.5 工程并完整解压，将 `$entry` 改为其中的 `.eprj3` 文件。该入口依赖同目录的 `pcb/` 和 `sch/`。

~~~powershell
$entry = Get-Item -LiteralPath '..\hardware\N32H473_KB84_PCB_V1_5\N32H473_KB84_PCB_V1_5.eprj3' -ErrorAction Stop
python -X utf8 -B tools/check_inputs.py --released "$($entry.DirectoryName)"
if ($LASTEXITCODE -ne 0) { throw '请先确认工程版本和文件完整性' }
~~~

脚本逐项核对 14 个文件，区分 `anonymized public` 公开版和 `archived original` 历史原版。公开版只对工程索引与 `matrix_layout.json` 的账户及本机来源字段做匿名化。其余 12 个文件保持原始字节。完整仓库中还会与 `verification/public-project.json` 交叉核对。这里的摘要只能识别输入版本。

### 2. 在副本上重铺并冷启动验证

以下命令会启动本机嘉立创EDA 专业版后台进程。每次选一个新目录，放在项目文件夹之外。若客户端未安装在默认位置，可向脚本追加 `--exe` 和可执行文件的完整路径。

~~~powershell
$result = Join-Path $PWD ("work/audit-" + [guid]::NewGuid().ToString("N"))
python -X utf8 -B tools/native_replay.py --project "$($entry.FullName)" --out "$result" --repour
if ($LASTEXITCODE -ne 0) { throw "请查看 $result 下的 run.json 和 native-log" }
Get-Content -LiteralPath "$result\run.json" -Encoding utf8
~~~

[Python 程序](tools/native_replay.py) 复制整个工程目录，在副本中调用 [原生脚本](tools/native.js) 的 `eda.pcb_PrimitivePour.rebuildAllCopperRegions()` 并保存。随后关闭该会话，重新打开落盘副本，读取双网表、两类 DRC 和完整飞线列表，再导出制造文件。省略 `--repour` 可直接检查已保存的铜面。应同时看到 `status = PASS` 与 `inputUnchanged = true`。运行日志可能含本机路径和会话标识，分享前请单独审查。

### 3. 可选的实铜与制造几何检查

两项检查使用额外的 Python 依赖。下面在独立虚拟环境中安装本次离线复核采用的版本。第二项还需要发布版 Gerber ZIP。实铜检查会逐个处理大量几何对象，可能需要数分钟。

~~~powershell
python -m venv "$result\venv"
$py = Join-Path $result 'venv\Scripts\python.exe'
& $py -m pip install shapely==2.2.0 gerbonara==1.6.3
& $py -X utf8 -B tools/geometry_check.py --pcb "$result\project-copy\pcb\PCB1.epcb2" --out "$result\geometry"
if ($LASTEXITCODE -ne 0) { throw '请检查实铜几何报告' }
& $py -X utf8 -B tools/cam_compare.py '..\manufacturing\KB84_PCB_V1_5_Gerber.zip' "$result\native-export\KB84_PCB_V1_5_Gerber.zip" --out "$result\cam.json"
if ($LASTEXITCODE -ne 0) { throw '请检查制造层差异' }
~~~

[实铜程序](tools/geometry_check.py) 包含 V1.5 的固定坐标和允许直接连接过孔的位置。改版后需检查这些前提。[CAM 程序](tools/cam_compare.py) 比较四个铜层、板框及指定钻孔几何，未覆盖阻焊、丝印和钢网。

## 已完成的验证及边界

- [原版重放记录](evidence/native-replay.json) 来自 2026-12-07。原工程客户端为 4.1.117，复核用 4.1.126。副本重铺两处，冷启动后原理图和 PCB DRC 均为 0，飞线为 0，原始输入未变化。该记录早于公开版的元数据匿名化。
- [原版实铜](evidence/原发布工程_实铜.json) 与 [重铺版实铜](evidence/新版重铺工程_实铜.json) 均通过 222 网、84 组灯与去耦、9 个散热孔等检查。原生日志中的 BOM 和 CPL 字节一致，Gerber ZIP 字节不同。初步比较未能判定两个内层，后续 [逐层 CAM 比较](evidence/制造图层比较.json) 确认受检几何一致。
- 这些证据描述已有工程。离线脚本不查询库存，原生 DRC 不测电流、温升、压降和 USB 枚举。新板仍需独立完成上电、逐键、逐灯及机械试装验证。

