# allegro-netlist-docs

把 Cadence Allegro / OrCAD 导出的 pstx 网表与 BOM，解析成「连接器 Pin → MCU 引脚」的端到端映射，并生成 MCU 管脚分配 Excel 与接口说明文档的 Codex / Claude Code skill。

适用于硬件工程师做原理图审查、控制器 IO 分配核对、接口文档归档。

## 这个 skill 做什么

输入是一组 Allegro 导出文件：

- `pstxnet.dat` — 网络拓扑
- `pstxprt.dat` — 器件清单
- `pstxchip.dat` — 器件引脚定义
- BOM（xlsx / csv）— 焊接状态与阻容值

输出四份交付物：

| 文件 | 内容 |
|---|---|
| `output/MCU_Pin_Hardware.md` | 按 MCU 引脚列功能、电平、电路原理、计算公式 |
| `output/Connector_Electrical_Interface.md` | 按连接器位号 + Pin 列电气类型、极性与接线说明 |
| `output/<项目名>_MCU_Pin_Assignment.xlsx` | 固定模板管脚表：MCU 管脚表 + 连接器映射 + 说明，严格按 `references/template-format.md` 生成 |
| `output/<项目目录名>_System_Block_Diagram.svg` | 功能级系统框图：控制器管脚 → 芯片功能 → 连接器 Pin；中间芯片不显示位号和型号 |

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

`export_pin_excel.py` 会同时生成管脚分配 Excel 和系统框图 SVG；需要单独重建框图时运行 `scripts/export_system_diagram.py <project_dir>`。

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

## 系统框图

系统框图按 [`references/system-diagram-format.md`](references/system-diagram-format.md) 生成：

- 每个唯一活动信号链一行，按功能模块分面板，显示“MCU/控制器管脚 → 芯片功能 → 连接器 Pin”。
- 中间芯片只标功能，例如 `RS-485 收发器`、`CAN 收发器`、`数字隔离器`；不显示器件位号、型号或 BOM 值。
- `signal_chain_rules.json` 的 `components.<ref>.diagram_label` 可指定功能名称；不配置时脚本从 `type` 归一化。
- 只有阻容或无法确认有效芯片的路径使用虚线框标为“直连 / 阻容网络”。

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
│   ├── export_pin_excel.py     # Excel 管脚表生成，并自动生成系统框图
│   └── export_system_diagram.py # 功能级系统框图 SVG 生成
└── references/
    ├── io_profile.example.json
    ├── signal_chain_rules.example.json
    ├── pin_descriptions.example.json
    ├── template-format.md
    └── system-diagram-format.md
```

## 依赖

- Python 3.9+
- `openpyxl`（导出 Excel 需要；单独运行 `export_system_diagram.py` 时也会复用同一套项目模块配置）

```powershell
pip install openpyxl
```

## 已知限制

- 只读 pstx 文本导出，不解析 `.brd` 二进制。
- 需要从 Allegro `Tools -> Reports` 导出 Net/Pin/Component 报告。
- 推断结果（极性、方向、有效电平）必须由硬件工程师复核。

## License

MIT

