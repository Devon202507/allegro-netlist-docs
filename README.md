# allegro-netlist-docs

把 Cadence Allegro / OrCAD 导出的 pstx 网表与 BOM，解析成「连接器 Pin → MCU 引脚」的端到端映射，并生成 MCU 管脚分配 Excel、接口说明文档和 MCU 系统架构图的 Codex / Claude Code skill。

适用于硬件工程师做原理图审查、控制器 IO 分配核对、接口文档归档，也适合固件开发做软硬件交接。

## 这个 skill 做什么

输入是一组 Allegro 导出文件：

- `pstxnet.dat` — 网络拓扑
- `pstxprt.dat` — 器件清单
- `pstxchip.dat` — 器件引脚定义
- BOM（xlsx / csv）— 焊接状态与阻容值

输出四类交付物：

| 文件 | 内容 |
|---|---|
| `output/MCU_Pin_Hardware.md` | 按 MCU 引脚列功能、电平、电路原理、计算公式 |
| `output/Connector_Electrical_Interface.md` | 按连接器位号 + Pin 列电气类型、极性与接线说明 |
| `output/<项目名>_MCU_Pin_Assignment.xlsx` | 固定模板管脚表：MCU 管脚表 + 连接器映射 + 说明，严格按 `references/template-format.md` 生成 |
| `output/MCU_Architecture.png/.pdf/.svg` | MCU 功能架构图：MCU 居中，左侧通信与输入、右侧控制与输出，按外设列出引脚与对端 |

核心能力是**信号链追踪**：从一个连接器引脚出发，穿过阻容、隔离器、收发器，一直追到 MCU 引脚，中间路径不进最终表格。

## 安装

把整个目录放到 agent 的 skills 目录下：

```powershell
# Codex / Claude Code / WorkBuddy / CodeBuddy 共用
# 真身放在这里，其他 agent 用 Junction 链过去
%USERPROFILE%\.agents\skills\allegro-netlist-docs\
```

Codex 会自动扫描 `~/.agents/skills`。Claude Code、WorkBuddy、CodeBuddy 需要在各自的 skills 目录下建一个 Junction：

```powershell
New-Item -ItemType Junction `
  -Path "$env:USERPROFILE\.claude\skills\allegro-netlist-docs" `
  -Target "$env:USERPROFILE\.agents\skills\allegro-netlist-docs"
```

本仓库附带 `link-skills.ps1`：把 `~/.agents/skills` 下所有 skill 一键同步链接到 Claude Code / WorkBuddy / CodeBuddy（Windows Junction，幂等，不会覆盖错误链接）。用法见脚本头部注释。

```powershell
pwsh -File link-skills.ps1            # 交互运行
pwsh -File link-skills.ps1 -WithoutPause   # 自动化
```

## 使用

在工程目录下准备好 Allegro 导出文件和 `io_profile.json`，然后：

```powershell
python -X utf8 <skill>\scripts\parse_allegro_io.py <project_dir>
python -X utf8 <skill>\scripts\export_pin_excel.py <project_dir>
```

`export_pin_excel.py` 生成管脚分配 Excel。另外，在工程目录准备 `architecture.json` 后运行 `scripts/export_architecture.py <project_dir>`，会生成 MCU 功能架构图（PNG + 矢量 PDF + 可编辑 SVG）。

`<project_dir>` 下应有：

```
project_dir/
├── pstxnet.dat
├── pstxprt.dat
├── pstxchip.dat
├── BOM.xlsx              # 可选
├── io_profile.json       # 从 references/io_profile.example.json 复制修改
├── signal_chain_rules.json   # 可选，从 references/signal_chain_rules.example.json 复制
└── pin_descriptions.json     # 正式交付应配置，从 references/pin_descriptions.example.json 复制
```

`io_profile.json` 至少要填 `mcu_refs` 和 `connector_refs`：

```json
{
  "project": "MyProject_ControlBoard_V1.0",
  "mcu_refs": ["U1"],
  "connector_refs": ["J1", "J2", "J3"],
  "reference_voltage_by_net": { "+3V3": 3.3, "+5V": 5.0 }
}
```

## 规则文件

`signal_chain_rules.json` 有七个键，按需填写：

- `components` — 按位号写显式通道。多通道器件**必须用物理引脚号**，四通道光耦这类引脚名重复的器件用引脚名会把所有通道合并成一个。
- `selections` — 连接器上协议二选一（CAN/RS-232、RS-485/RS-232）的选焊定义。
- `exclude_nets` — 不参与映射的公共端/屏蔽层网络。
- `no_map_pins` — 确认为无映射的连接器引脚。
- `group_mappings` — 网表无法区分并联通道时的人工映射。
- `power_only_pins` — 纯电源/功率端子。
- `signal_types` — 网络名 → 端口电气类型，直接决定接口文档的「端口电气类型」列。
- `connector_notes` — 未映射引脚的项目说明，支持 `by_pin` / `by_ref` / `by_net`。

`pin_descriptions.json` 四个键：`module_order`（功能模块顺序）、`module_of`（网络 → 功能模块，支持 `__contains__` 模糊匹配）、`description_of`（网络 → 一句电路描述）、`notes`（待确认项）。缺少该文件时脚本只能生成通用预览；正式交付必须补齐项目模块、描述和待确认项。

## Excel 固定模板

Excel 不是自由排版，必须严格按 [`references/template-format.md`](references/template-format.md) 生成：

- 工作表顺序固定：每个 MCU 位号一张管脚表，随后是 `连接器映射`、`说明`。
- MCU 表固定 6 列 `PORT / PIN / 功能模块 / 描述 / 网络名 / 引脚号`；连接器映射固定 7 列；说明页固定 2 列。
- 功能模块可用 `pin_descriptions.json` 的 `module_order` 明确排序；未列出的模块排在最后，按物理引脚号排序。
- 字体、表头颜色、边框、列宽、行高、连续模块合并、冻结窗格、自动筛选和 A4 横向打印参数均由脚本固定。

## MCU 系统架构图

架构图按 [`references/architecture.example.json`](references/architecture.example.json) 的格式编写工程目录的 `architecture.json`，再由 `scripts/export_architecture.py` 生成：

- 以 MCU 为中心，左侧放通信与输入，右侧放控制与输出；每组按外设或功能列出引脚端口名、对端用途和连接器位号。
- 箭头方向以 MCU 为准；`uncertain: true` 的分组用虚线表示待确认通路。
- 可用 `layout` 字段把左右两列再分成带标题的分区（如“现场总线与存储”“运动与功率控制”），每项恰好出现一次；不配置时按输入/输出自动分列。
- 脚本会校验每个引脚号、网络名和连接器端点是否与解析出的拓扑一致，写错会直接报错。
- 交付 PNG、矢量 PDF 和可编辑 SVG 三种格式。
- 分组、方向、说明文字需要结合原理图人工编写，脚本只负责校验和渲染。

## 设计原则

- **事实与推论分开。** 引脚、网络、阻容值、芯片型号只来自网表/BOM；NPN/PNP、A/B 极性、有效电平属于推论，必须写明判定依据并列入人工复核清单。
- **缺失值标 `【待确认】`，NOP 器件标 `SUSPECTED_NOT_POPULATED`**，不补造参数。
- **差分对不互连。** RS-485/CAN 的 A/B（CANH/CANL）之间绝不导通。
- **BOM 为准。** BOM 值与网表值冲突时以 BOM 为准；选焊路径以 BOM 实际焊接状态决定默认路径。

## 目录结构

```
allegro-netlist-docs/
├── SKILL.md                 # agent 入口：工作流、规则文件用法、防幻觉纪律
├── agents/openai.yaml       # Codex UI 元数据
├── scripts/
│   ├── parse_allegro_io.py     # 网表/BOM 解析、信号链追踪、Markdown 渲染
│   ├── export_pin_excel.py     # Excel 管脚表生成
│   └── export_architecture.py  # MCU 功能架构图（PNG / PDF / SVG）
└── references/
    ├── architecture.example.json
    ├── io_profile.example.json
    ├── signal_chain_rules.example.json
    ├── pin_descriptions.example.json
    └── template-format.md
```

## 依赖

- Python 3.9+
- `openpyxl`（导出 Excel）
- `reportlab`、`pymupdf`（生成架构图的 PDF 与 PNG）

```powershell
pip install openpyxl reportlab pymupdf
```

## 已知限制

- 只读 pstx 文本导出，不解析 `.brd` 二进制。
- 需要从 Allegro `Tools -> Reports` 导出 Net/Pin/Component 报告。
- 推断结果（极性、方向、有效电平）必须由硬件工程师复核。

## License

MIT

