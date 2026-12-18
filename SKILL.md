---
name: allegro-netlist-docs
description: Parse Cadence Allegro/OrCAD pstx netlists (pstxnet.dat / pstxprt.dat / pstxchip.dat) and BOM into net-pin topology, trace connector-to-MCU signal chains, and generate MCU pin-assignment Excel, interface Markdown docs, and a function-only system block diagram. Use when the user works with Allegro/OrCAD schematic netlist exports, pstx*.dat files, or asks for connector/MCU pin mapping, interface documentation, or system block diagrams.
---

# Allegro 网表解析与接口文档生成

本技能附带一套经过项目验证的解析脚本，用于把 Cadence Allegro/OrCAD 导出的 pstx 网表与 BOM 转换成连接器 ↔ MCU 的端到端映射、MCU 管脚分配 Excel、接口说明文档和系统框图。直接复用脚本，只把"读图判断"的部分留给人工规则文件。

## 资源

| 路径 | 用途 |
|------|------|
| `scripts/parse_allegro_io.py` | 网表/BOM 解析、拓扑构建、信号链追踪、Markdown 渲染，全部 CLI 参数化 |
| `scripts/export_pin_excel.py` | 生成管脚分配 Excel（PORT/PIN/功能模块/描述 + 网络名 + 连接器映射） |
| `scripts/export_system_diagram.py` | 生成功能级系统框图 SVG；可单独运行，也会由 `export_pin_excel.py` 自动调用 |
| `references/io_profile.example.json` | 项目配置模板：MCU/连接器位号、参考电压 |
| `references/signal_chain_rules.example.json` | 显式信号链规则模板：器件通道、选焊路径、人工分组、排除网络 |
| `references/pin_descriptions.example.json` | 交付级管脚表配置模板：模块顺序、功能模块、描述、待确认项 |
| `references/template-format.md` | 必须遵守的 Excel 固定模板规格：工作表、列、样式、合并、筛选和打印参数 |
| `references/system-diagram-format.md` | 系统框图的固定内容和去型号规则：控制器管脚、芯片功能、连接器三列关系 |

## 工作流

1. **探查**：列出工程目录下的 `pstxnet.dat`、`pstxprt.dat`、`pstxchip.dat`、BOM（xlsx/csv）、原理图 PDF。确认 BOM 列名（RefDes/Part Number/Value/Populate 或 DNP/DNI）后开工；`.brd` 二进制不可解析，需要时请用户从 Allegro `Tools -> Reports` 导出 Net/Pin/Component 报告。
2. **配置**：在工程目录建 `io_profile.json`（复制模板并改 `mcu_refs`、`connector_refs`、`reference_voltage_by_net`），并复制 `pin_descriptions.example.json` 为 `pin_descriptions.json`，补齐 `module_order`、`module_of`、`description_of`、`notes`。BOM 值与网表值冲突时以 BOM 为准。生成正式 Excel 前必须完整阅读 `references/template-format.md`。
3. **运行**：
   ```powershell
   python -X utf8 <skill>\scripts\parse_allegro_io.py <project_dir>
   python -X utf8 <skill>\scripts\export_pin_excel.py <project_dir>
   ```
   第二条命令会同时生成管脚分配 Excel 和 `<项目目录名>_System_Block_Diagram.svg`。系统框图也可用 `scripts/export_system_diagram.py <project_dir>` 单独重建。可选参数：`--profile`、`--mcu-refs U12,U14`、`--connector-refs J1,J2`、`--bom`、`--netlist-dir`、`--output-dir`。
4. **审查未映射引脚**：打开 `output/signal_chains.json` 与 Markdown 中的"待确认"项，逐条对照原理图判断是漏配、选焊分支还是确实不相关。
5. **补规则**：把确认的通道关系写入 `signal_chain_rules.json`（见下节），重跑，直到关键映射齐全、无跨差分对误连。
6. **出交付物**：Markdown 两份 + Excel 管脚表 + 系统框图。Excel 必须严格按 `references/template-format.md` 生成；系统框图必须按 `references/system-diagram-format.md` 生成，中间芯片只显示功能，不显示位号和型号；渲染检查版式及可读性。

## 关键经验（踩过的坑）

- **通道匹配按引脚名，但多通道器件必须用物理引脚号。** 脚本 `physical_pins()` 返回 物理号→引脚名 的映射；`signal_chain_rules.json` 的 channels 两种写法都接受（`VI1/VO1` 或 `1/16`）。四通道光耦这类**引脚名重复**的器件（四个 `C`、四个 `A`）只能靠物理号区分，用引脚名会把所有通道合并成一个。显式规则一旦存在就**独占**该器件的穿越逻辑，不再叠加通用规则。
- **公共回流网络要放进 `exclude_nets`。** 例如 `DI_COM` 是多路 DI 的共用回流端，追踪器进入后会在通道间扇出，把每个 DI 都映射到全部 MCU 引脚。脚本在起点、两脚阻容穿越、器件内穿越三处都会跳过 `exclude_nets`。
- **无源器件直通 + 通用导电规则**，覆盖 80% 的情况：两脚 R/FB/L/保险丝直接穿越；BJT 走 B↔C、B↔E；MOSFET 走 G↔D/S；逻辑门 N A ↔ N Y；光耦/SSR A/K ↔ C/E；收发器只连 bus↔logic（CAN 的 TXD↔CANH/CANL，RS-232 按 T N IN↔T N OUT 配对，避免 R2IN→R1OUT 串扰）。NOP/DNP 器件永不穿越。
- **电源网络过滤要精确。** 只屏蔽真正的电源轨（`+3V...`、`+V_`、`VBAT`、`VDD*`、`VCC*`），不要按前缀 `BAT` 屏蔽——`BAT_RS232_TX`、`BAT_SW+` 是信号。电源级输出（如制动电阻端）用 `power_only_pins` 标注而不追踪。
- **差分对不互连。** RS-485/CAN 的 A/B（CANH/CANL）之间绝不导通，否则信号链会在差分对之间扇出污染结果。
- **事实与推论分开。** 引脚、网络、阻容值、芯片型号只来自网表/BOM；NPN/PNP、A/B 极性、有效电平等属于推论，必须写明判定依据并列入【需硬件工程师人工复核清单】；缺失值标 `【待确认】`；NOP 器件标 `SUSPECTED_NOT_POPULATED` 并说明对通路的影响。
- **选焊路径**：BOM 焊接状态决定默认路径，写进 `selections`，每个选项列 `required_populated` / `expected_not_populated` / `mapping` / `implementation`。默认路径以 BOM 实际焊接为准，并把备选路径一并列出。
- **表格只保留端到端**：用户要的是"连接器 Pin → MCU 引脚 + 一句电路原理"，中间路径不进表。Excel 按功能模块分组（不是按引脚号顺序），模块列合并单元格，列：PORT/PIN/功能模块/描述 + 网络名 + 连接器映射。
- **系统框图展示功能，不展示型号**：每行固定为“MCU/控制器管脚 → 芯片功能 → 连接器 Pin”。中间节点只写 `RS-485 收发器`、`CAN 收发器`、`数字隔离器` 等功能，不写位号、型号或 BOM 值；只有无源器件的路径用虚线标成“直连 / 阻容网络”。

## 规则文件用法

`signal_chain_rules.json` 六个键：
- `components`：按位号写显式通道，如 U43 隔离器 VI1↔VO1，U44 CAN 收发器 TXD/RXD ↔ CANH/CANL。可选的 `diagram_label` 用于系统框图功能名称；它只能写功能，不得写型号或位号。
- `selections`：连接器上协议二选一（CAN/RS-232、RS-485/RS-232）的选焊定义，含默认判定依据。
- `exclude_nets`：不参与映射的公共端/屏蔽层网络（如 `DI_COM1`、`DI_COM2`）。
- `no_map_pins`：确认为无映射的连接器引脚。
- `group_mappings`：网表无法区分并联光耦通道等场合的人工映射，注明依据与复核点。
- `power_only_pins`：纯电源/功率端子，不追踪信号链。
- `drive_channels`（可选）：收发器的驱动侧通道，只作说明用，不参与映射（如 CAN 的 TXD→CANH/CANL）。
- `connector_notes`（可选）：未映射连接器引脚的项目说明，支持 `by_pin`（`"J1.5"` 精确）、`by_ref`（整连接器）、`by_net`（网络名子串）三种写法；没有命中时走通用兜底逻辑。
- `signal_types`（可选）：网络名 → 端口电气类型，直接决定接口文档的"端口电气类型"列（如 `CAN_H_O: CAN-H`、`DIN1: DI-光耦隔离输入 1`）。支持 `"前缀*"` 通配。电源/地/电机输出必须在这里显式声明，否则通用规则会把 `+VIN` 误判成 DI。

`pin_descriptions.json` 四个键：

- `module_order`（推荐）：功能模块的完整顺序数组。交付级的模块顺序由项目配置明确给出；未列入的模块排在最后并按物理引脚号排序。
- `module_of`（正式交付必需）：网络→功能模块，支持精确网络名和 `__contains__` 子串匹配。
- `description_of`（正式交付必需）：网络→一句电路描述；脚本会自动追加对应的连接器位置，不要重复写。
- `notes`（推荐）：写入"说明"页的待确认项。

脚本缺少该文件时仍能生成预览表，但内置通用规则只能作为初稿，不能当作已按项目模板确认的正式交付表。

## 交付物与检查

- `output/MCU_Pin_Hardware.md`：按 MCU 引脚列功能、电平、电路原理、计算公式代入（分压比、RC 截止频率、采样电阻与放大倍数）。
- `output/Connector_Electrical_Interface.md`：按连接器位号 + Pin 顺序列电气类型、极性与接线说明。
- `output/<项目名>_MCU_Pin_Assignment.xlsx`：必须按 `references/template-format.md` 生成。工作表顺序固定为“每个 MCU 位号一张表 → 连接器映射 → 说明”；MCU 表固定 6 列，连接器映射固定 7 列，按功能模块顺序分组，表头填充 `D9E1F2`，宋体 11、表头加粗、细黑边框、连续模块合并、冻结窗格、自动筛选、A4 横向适宽、重复第 2 行标题。MCU sheet 由 `io_profile.json` 的 `mcu_refs` 决定，"电路摘要"列优先取 `group_mappings`，其次取 `components` 里的 `type`，不依赖位号硬编码。
- `output/<项目目录名>_System_Block_Diagram.svg`：按 `references/system-diagram-format.md` 生成。按功能模块分面板，每行显示控制器管脚 → 芯片功能 → 连接器 Pin；中间芯片不得出现位号、型号或 BOM 值；无源直连使用虚线“直连 / 阻容网络”。
- 交付前用 WPS/Excel COM 把 xlsx 转 PDF 再转 PNG 目视核对版式；Markdown 中的【待确认】与【需人工复核】条目必须在回复里汇总。

## 防幻觉纪律

所有阻容值、芯片型号、参考电压、引脚号以输入文件为准；推论必须带依据；没把握就标待确认，绝不补造参数。
