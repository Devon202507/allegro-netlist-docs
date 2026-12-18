"""Generate a pin-assignment Excel in the style of the MA35D16AJ87C reference table."""
from __future__ import annotations
import json
import re
import sys
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

# Works both inside the skill folder and in a project that vendors the script.
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import parse_allegro_io as m  # noqa: E402

PROJECT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path.cwd()
OUT = PROJECT / "output" / f"{PROJECT.name}_MCU_Pin_Assignment.xlsx"

FONT = Font(name="宋体", size=11)
FONT_BOLD = Font(name="宋体", size=11, bold=True)
FONT_TITLE = Font(name="宋体", size=14, bold=True)
THIN = Side(style="thin", color="000000")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD_FILL = PatternFill("solid", fgColor="D9E1F2")
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)


def short_port(pin_name: str) -> str:
    """Extract the GPIO port name, e.g. 'PA0/WKUP/...' -> 'PA0'."""
    head = pin_name.split("/")[0].strip()
    return head


PROJECT_OVERRIDES = {}


def load_overrides(project_dir: Path):
    """Optional per-project overrides: module order, module_of / description / notes.

    A project supplies `pin_descriptions.json` to override or extend the
    generic rules. For a deliverable that follows the reference template,
    provide this file and review every generated row.
    """
    global PROJECT_OVERRIDES
    path = project_dir / "pin_descriptions.json"
    if path.exists():
        PROJECT_OVERRIDES = json.loads(path.read_text(encoding="utf-8"))


def module_of(net: str) -> str:
    """Functional module for a net. Project rules win; only universal fallbacks are built in."""
    n = (net or "").upper()
    custom = PROJECT_OVERRIDES.get("module_of", {})
    if net in custom:
        return custom[net]
    for token, mod in custom.get("__contains__", {}).items():
        if token.upper() in n:
            return mod
    if n in ("NC", ""):
        return "未使用"
    # Universal fallbacks only. Anything project-specific belongs in pin_descriptions.json.
    if "CAN" in n:
        return "CAN"
    if "485" in n or "RS485" in n:
        return "RS-485"
    if "RS232" in n or "UART" in n:
        return "UART/RS-232"
    if "_ADC" in n or "_AI" in n:
        return "ADC 采样"
    if n.startswith(("DI", "DIN")) or "_DI_" in n:
        return "DI 数字量输入"
    if n.startswith(("DO", "DOUT")) or "_DO_" in n:
        return "DO 数字量输出"
    if "I2C" in n or "MPU" in n:
        return "I2C/IMU"
    if "SPI" in n or "QSPI" in n:
        return "SPI"
    if "SWD" in n or "SWCLK" in n or n in ("NRST", "MCU_NRST", "BOOT0"):
        return "调试/系统"
    return "GPIO/其他"


def description_of(net: str, ref: str, part_data, chains) -> str:
    n = (net or "").upper()
    custom = PROJECT_OVERRIDES.get("description_of", {})
    conn = sorted({f"{c['connector']}.{c['connector_pin']}" for c in chains if c["mcu"] == ref and c["mcu_net"] == net})
    tail = f"；对应 {', '.join(conn)}" if conn else ""
    if net in custom:
        return custom[net] + tail
    if n in ("NC", ""):
        return "未连接"
    if "CAN" in n:
        return "CAN 收发器接口" + tail
    if "485" in n or "RS485" in n:
        return "RS-485 收发器接口" + tail
    if "RS232" in n or "UART" in n:
        return "串口" + tail
    if "_ADC" in n or "_AI" in n:
        return "ADC 采样输入（分压比/增益按实际 BOM 计算）" + tail
    if n.startswith(("DI", "DIN")) or "_DI_" in n:
        return "数字量输入" + tail
    if n.startswith(("DO", "DOUT")) or "_DO_" in n:
        return "数字量输出" + tail
    if "LED" in n:
        return "指示灯控制" + tail
    if "SWD" in n or "SWCLK" in n:
        return "SWD 调试接口" + tail
    if n in ("NRST", "MCU_NRST"):
        return "复位" + tail
    if "BOOT0" in n:
        return "启动模式选择"
    if "I2C" in n or "MPU" in n:
        return "I2C 总线" + tail
    if "SPI" in n or "QSPI" in n:
        return "SPI 总线" + tail
    if n in ("VDD", "VSS", "VDDA", "VSSA", "VREF+", "+", "-"):
        return "电源"
    return net + tail


MODULE_ORDER = [
    "电源/地", "时钟", "调试/系统", "以太网 RMII", "CAN", "RS-485", "UART/RS-232",
    "ADC 采样", "DI 数字量输入", "DO 数字量输出", "DO/GPIO 控制", "I2C/IMU", "SPI", "GPIO/其他", "未使用",
]


def configured_module_order():
    """Return the exact module order configured for the project.

    When `module_order` is omitted, use the reference template's built-in
    order. Unlisted modules are placed afterwards in physical-pin order.
    """
    order = PROJECT_OVERRIDES.get("module_order")
    if order is None:
        return MODULE_ORDER
    if not isinstance(order, list) or not order or not all(isinstance(x, str) and x.strip() for x in order):
        raise ValueError("pin_descriptions.json: module_order must be a non-empty list of module names")
    if len(order) != len(set(order)):
        raise ValueError("pin_descriptions.json: module_order contains duplicate module names")
    return order


def build_rows(ref: str, design, chains):
    rows = []
    for pin in sorted(design.physical_pins(ref), key=m.pin_sort_key):
        name = design.physical_pins(ref)[pin]
        net = design.net_for_physical_pin(ref, pin) or "NC"
        port = short_port(name)
        upper = name.upper()
        is_power = upper.startswith(("VDD", "VSS", "VBAT", "VDDA", "VSSA", "VREF", "VCAP"))
        is_clock = "OSC" in upper
        if is_power:
            mod = "电源/地"
        elif is_clock:
            mod = "时钟"
        else:
            mod = module_of(net)
        desc = description_of(net, ref, design.part_data, chains)
        if is_power:
            if upper.startswith("VCAP"):
                desc = f"内核电容引脚，接 {net}" if net not in ("NC", "") else "内核电容引脚"
            else:
                desc = f"电源引脚，接 {net}" if net not in ("NC", "") else "电源引脚"
        elif is_clock:
            desc = "外部晶振" + (f"，接 {net}" if net not in ("NC", "") else "")
        rows.append({
            "pin": pin,
            "port": port,
            "pin_name": name,
            "module": mod,
            "desc": desc,
            "net": net,
        })
    order_names = configured_module_order()
    order = {name: i for i, name in enumerate(order_names)}
    fallback_rank = len(order_names)
    rows.sort(key=lambda r: (order.get(r["module"], fallback_rank), m.pin_sort_key(r["pin"])))
    return rows


def setup_print(ws):
    """Landscape, fit all columns on one page width, repeat the header row."""
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = "2:2"
    ws.print_options.horizontalCentered = True


def write_sheet(wb, title, ref, design, chains):
    ws = wb.create_sheet(title)
    part = design.part_data.get(ref, {})
    ws.merge_cells("A1:F1")
    ws["A1"] = f"{ref} {part.get('value', '')} 管脚功能分配表"
    ws["A1"].font = FONT_TITLE
    ws["A1"].alignment = CENTER
    ws.row_dimensions[1].height = 26

    headers = ["PORT", "PIN", "功能模块", "描述", "网络名", "引脚号"]
    for col, text in enumerate(headers, 1):
        cell = ws.cell(2, col, text)
        cell.font = FONT_BOLD
        cell.alignment = CENTER
        cell.border = BORDER
        cell.fill = HEAD_FILL
    ws.row_dimensions[2].height = 20

    rows = build_rows(ref, design, chains)
    # Group consecutive rows by module so merged cells look like the reference.
    start = 0
    for i in range(1, len(rows) + 1):
        if i == len(rows) or rows[i]["module"] != rows[start]["module"]:
            r0 = start + 3
            r1 = i + 2
            for k, row in enumerate(rows[start:i]):
                r = r0 + k
                values = [row["port"], row["pin_name"], None, row["desc"], row["net"], int(row["pin"])]
                for col, val in enumerate(values, 1):
                    cell = ws.cell(r, col, val)
                    cell.font = FONT
                    cell.border = BORDER
                    cell.alignment = LEFT if col in (2, 4) else CENTER
            if r1 > r0:
                ws.merge_cells(start_row=r0, start_column=3, end_row=r1, end_column=3)
            ws.cell(r0, 3, rows[start]["module"]).font = FONT_BOLD
            ws.cell(r0, 3).alignment = CENTER
            for r in range(r0, r1 + 1):
                ws.cell(r, 3).border = BORDER
            start = i

    widths = {"A": 14, "B": 34, "C": 16, "D": 52, "E": 26, "F": 8}
    for col, w in widths.items():
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A3"
    ws.auto_filter.ref = f"A2:F{len(rows) + 2}"
    setup_print(ws)
    return ws


def compact_pin(name: str) -> str:
    """Shorten 'PA7/SPI0_MOSI/ADC01_IN7/TIM...' to 'PA7 (ADC01_IN7)'."""
    parts = [x.strip() for x in name.split("/") if x.strip()]
    if len(parts) <= 1:
        return name
    head = parts[0]
    extras = [x for x in parts[1:] if x.upper().startswith(("ADC", "TIM", "USART", "I2C", "SPI", "CAN"))]
    if not extras:
        return head
    # Prefer an ADC channel or a timer channel as the most useful hint.
    pick = None
    for token in extras:
        u = token.upper()
        if u.startswith("ADC"):
            pick = token
            break
    if pick is None:
        pick = extras[0]
    return f"{head} ({pick})"


def write_connector_sheet(wb, design, chains):
    ws = wb.create_sheet("连接器映射")
    ws.merge_cells("A1:G1")
    ws["A1"] = "对外连接器 ↔ MCU 管脚映射"
    ws["A1"].font = FONT_TITLE
    ws["A1"].alignment = CENTER
    ws.row_dimensions[1].height = 26

    headers = ["连接器", "Pin", "网络名", "MCU", "MCU 管脚", "MCU 网络", "电路摘要"]
    for col, text in enumerate(headers, 1):
        cell = ws.cell(2, col, text)
        cell.font = FONT_BOLD
        cell.alignment = CENTER
        cell.border = BORDER
        cell.fill = HEAD_FILL

    display = m.active_signal_chains(design, chains)
    seen = set()
    r = 3
    for chain in sorted(display, key=lambda c: (m.ref_sort_key(c["connector"]), m.pin_sort_key(c["connector_pin"]))):
        key = (chain["connector"], chain["connector_pin"], chain["mcu"], chain["mcu_pin"])
        if key in seen:
            continue
        seen.add(key)
        impl = m.chain_implementation([chain], design)
        values = [chain["connector"], chain["connector_pin"], chain["connector_net"], chain["mcu"], compact_pin(chain["mcu_pin"]), chain["mcu_net"], impl]
        for col, val in enumerate(values, 1):
            cell = ws.cell(r, col, val)
            cell.font = FONT
            cell.border = BORDER
            cell.alignment = LEFT if col in (3, 5, 6, 7) else CENTER
        r += 1

    for col, w in {"A": 10, "B": 7, "C": 24, "D": 8, "E": 18, "F": 24, "G": 48}.items():
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A3"
    ws.auto_filter.ref = f"A2:G{r - 1}"
    setup_print(ws)
    return ws


def write_notes(wb, design, chains):
    ws = wb.create_sheet("说明")
    ws.merge_cells("A1:B1")
    ws["A1"] = "生成说明与待确认项"
    ws["A1"].font = FONT_TITLE
    ws["A1"].alignment = CENTER
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 90

    profile = design.profile
    mcus = ", ".join(f"{ref} {design.part_data.get(ref, {}).get('value', '')}" for ref in profile.get("mcu_refs", []))
    controllers = ", ".join(f"{ref} {design.part_data.get(ref, {}).get('value', '')}" for ref in profile.get("controller_refs", []) if ref not in profile.get("mcu_refs", []))
    notes = [
        ("项目", profile.get("project", design.project_dir.name)),
        ("主控 MCU", mcus),
        ("其他控制器", controllers or "无"),
        ("数据来源", "pstxnet.dat / pstxprt.dat / pstchip.dat + BOM"),
        ("引脚号与默认功能名", "来自 pstchip.dat 库定义，属事实"),
        ("功能模块与描述", "依据网络名与信号链推论，需硬件工程师复核"),
        ("信号链覆盖", f"{len(chains)} 条连接器↔控制器链路，覆盖 {len({(c['connector'], c['connector_pin']) for c in chains})} 个连接器管脚"),
        ("", ""),
    ]
    notes += [(f"待确认 {i}", text) for i, text in enumerate(PROJECT_OVERRIDES.get("notes", []), 1)]
    notes += [
        ("", ""),
        ("重跑命令", f"python -X utf8 scripts\\parse_allegro_io.py {design.project_dir.name}"),
        ("本表生成", "python -X utf8 scripts\\export_pin_excel.py"),
    ]
    r = 2
    for key, val in notes:
        a = ws.cell(r, 1, key)
        b = ws.cell(r, 2, val)
        a.font = FONT_BOLD if key else FONT
        b.font = FONT
        a.alignment = LEFT
        b.alignment = LEFT
        a.border = BORDER
        b.border = BORDER
        r += 1
    return ws


def main():
    project = PROJECT.resolve()
    load_overrides(project)
    design = m.DesignData(project, (project / "io_profile.json").resolve())
    chains = m.trace_signal_chains(design)
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for ref in design.profile.get("mcu_refs", []):
        write_sheet(wb, ref, ref, design, chains)
    write_connector_sheet(wb, design, chains)
    write_notes(wb, design, chains)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    wb.save(OUT)
    from export_system_diagram import export_system_diagram

    diagram = export_system_diagram(
        project,
        OUT.parent,
        design=design,
        chains=chains,
        module_resolver=module_of,
        module_order=configured_module_order(),
    )
    print(f"saved: {OUT}")
    print(f"saved: {diagram}")


if __name__ == "__main__":
    main()
