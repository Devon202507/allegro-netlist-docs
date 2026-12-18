"""Generate a functional connector-to-controller system block diagram as SVG.

The diagram deliberately shows chip functions only. It never prints chip
reference designators or part numbers from BOM/netlist values.
"""
from __future__ import annotations

import html
import json
import re
import sys
from collections import OrderedDict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import parse_allegro_io as m  # noqa: E402


FONT = "Microsoft YaHei, SimSun, Arial, sans-serif"
PAGE_W = 1680
MARGIN = 28
COL_GAP = 20
PANEL_W = (PAGE_W - 2 * MARGIN - COL_GAP) // 2
ROW_H = 58
PANEL_HEADER_H = 52
PANEL_BOTTOM_PAD = 16
TOP_Y = 116

MCU_FILL = "#e0f2fe"
MCU_STROKE = "#0284c7"
CHIP_FILL = "#dcfce7"
CHIP_STROKE = "#16a34a"
CONN_FILL = "#ede9fe"
CONN_STROKE = "#7c3aed"
DIRECT_FILL = "#f1f5f9"
DIRECT_STROKE = "#64748b"
INK = "#0f172a"
MUTED = "#475569"


def _rules_for(project_dir: Path) -> dict:
    path = project_dir / "signal_chain_rules.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _strip_model_tokens(label: str, ref: str, design) -> str:
    """Remove a component's BOM value from an authored functional label."""
    text = " ".join(str(label or "").split())
    value = str(design.part_data.get(ref, {}).get("value", "") or "").strip()
    if value:
        text = re.sub(re.escape(value), " ", text, flags=re.IGNORECASE)
        tokens = [
            token for token in re.split(r"[\s/,()]+", value)
            if len(token) >= 2 and any(ch.isdigit() for ch in token) and any(ch.isalpha() for ch in token)
        ]
        for token in sorted(tokens, key=len, reverse=True):
            text = re.sub(re.escape(token), " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+/\s+", " ", text)
    return " ".join(text.split()).strip(" -_/,")


def functional_label(ref: str, component_rule: dict, module: str, design) -> str:
    """Return a human-readable chip function without a model or refdes."""
    explicit = _strip_model_tokens(component_rule.get("diagram_label", ""), ref, design)
    if explicit:
        return explicit

    raw = str(component_rule.get("type", "") or "")
    text = raw.upper()
    if ("RS-485" in text or "RS485" in text) and ("RS-422" in text or "RS422" in text):
        return "RS-485/RS-422 收发器"
    if "RS-485" in text or "RS485" in text:
        return "RS-485 收发器"
    if "RS-422" in text or "RS422" in text:
        if "RECEIVER" in text or "接收" in raw:
            return "RS-422 接收器"
        return "RS-422 收发器"
    if re.search(r"\bCAN\b", text) or "CAN收发" in raw:
        return "CAN 收发器"
    if "RS-232" in text or "RS232" in text:
        return "RS-232 收发器"
    if "DIGITAL ISOLATOR" in text or "数字隔离器" in raw:
        return "数字隔离器"
    if "OPTOCOUPLER" in text or "光耦" in raw:
        if "QUAD" in text or "四通道" in raw:
            return "四通道光耦"
        return "光耦隔离器"
    if "CURRENT-SENSE" in text or "CURRENT SENSE" in text or "电流检测" in raw:
        if "BRAKE" in text or "抱闸" in raw:
            return "抱闸电流检测放大器"
        return "电流检测放大器"
    if "CURRENT MONITOR" in text or "电流监测" in raw:
        return "电流监测器"
    if "OP-AMP" in text or "OPAMP" in text or "运放" in raw:
        if "BUFFER" in text or "缓冲" in raw:
            return "运放缓冲器"
        return "运算放大器"
    if "COMPARATOR" in text or "比较器" in raw:
        return "比较器"
    if "SCHMITT" in text or "施密特" in raw:
        return "施密特反相器" if ("INVERTER" in text or "反相" in raw) else "施密特整形器"
    if "INVERTER" in text or "反相器" in raw:
        return "反相器"
    if re.search(r"\bSSR\b", text) or "SOLID STATE RELAY" in text or "固态继电器" in raw:
        return "固态继电器"
    if "MOSFET" in text:
        return "MOSFET"
    if "NPN" in text or "PNP" in text or "三极管" in raw:
        return "三极管"
    if "FPGA" in text:
        return "FPGA"
    if "EEPROM" in text or "电可擦" in raw:
        return "EEPROM"
    if "LEVEL SHIFT" in text or "电平转换" in raw:
        return "电平转换器"
    if "LOAD SWITCH" in text or "POWER SWITCH" in text or "负载开关" in raw:
        return "负载开关"
    if re.search(r"\bLDO\b", text) or "REGULATOR" in text or "稳压" in raw:
        return "稳压器"
    if re.search(r"\bADC\b", text):
        return "ADC"
    if re.search(r"\bDAC\b", text):
        return "DAC"
    if "BUFFER" in text or "缓冲" in raw:
        return "缓冲器"
    if "DRIVER" in text or "驱动" in raw:
        return "驱动芯片"
    if "LOGIC" in text or "逻辑" in raw:
        return "逻辑器件"

    module_text = str(module or "")
    mod = module_text.upper()
    if "RS-485" in mod:
        return "RS-485 收发器"
    if "RS-232" in mod or "UART" in mod:
        return "RS-232 收发器"
    if re.search(r"\bCAN\b", mod):
        return "CAN 收发器"
    if "编码器" in module_text or "SSI" in mod:
        return "编码器接口"
    if any(token in module_text for token in ("电流采样", "电压采样", "温度采样", "ADC")):
        return "信号调理"
    if "保护" in module_text or "检测" in module_text:
        return "保护/监测"
    if "抱闸" in module_text or "DO" in mod:
        return "驱动级"
    if "FPGA" in mod:
        return "FPGA"
    return "接口器件"


def _active_refs(chain: dict, component_rules: dict) -> list[str]:
    """Return chip-like intermediate refs in path order, excluding passives."""
    refs = []
    for item in chain.get("path", []):
        ref = item.get("ref", "")
        if not ref or ref == chain.get("mcu"):
            continue
        rule = component_rules.get(ref, {})
        if re.match(r"^(R|C|L|FB|F)\d", ref, re.IGNORECASE) and not rule.get("diagram_label"):
            continue
        if ref in component_rules or re.match(r"^(U|IC)\d", ref, re.IGNORECASE):
            if ref not in refs:
                refs.append(ref)
    return refs


def _short_pin(pin_name) -> str:
    parts = [part.strip() for part in str(pin_name or "").split("/") if part.strip()]
    return parts[0] if parts else str(pin_name or "")[:10]


def _safe_pin_key(pin) -> tuple:
    try:
        return m.pin_sort_key(pin)
    except Exception:
        return (99, str(pin))


def _safe_ref_key(ref) -> tuple:
    try:
        return m.ref_sort_key(ref)
    except Exception:
        return (99, str(ref))


def _truncate(text: str, limit: int) -> str:
    text = str(text or "")
    return text if len(text) <= limit else text[: max(1, limit - 1)] + "…"


def _esc(text) -> str:
    return html.escape(str(text or ""), quote=True)


def _text(x, y, value, size=12, weight=400, fill=INK, anchor="start") -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FONT}" font-size="{size}" '
        f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">{_esc(value)}</text>'
    )


def _multiline(x, y, lines, size=11, weight=400, fill=INK, anchor="middle", line_h=14) -> str:
    if len(lines) == 1:
        return _text(x, y, lines[0], size=size, weight=weight, fill=fill, anchor=anchor)
    first_y = y - line_h / 2
    tspans = []
    for index, line in enumerate(lines[:2]):
        dy = "0" if index == 0 else str(line_h)
        tspans.append(f'<tspan x="{x:.1f}" dy="{dy}">{_esc(line)}</tspan>')
    return (
        f'<text x="{x:.1f}" y="{first_y:.1f}" font-family="{FONT}" font-size="{size}" '
        f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">{"".join(tspans)}</text>'
    )


def _function_lines(labels: list[str]) -> tuple[list[str], bool]:
    if not labels:
        return ["直连 / 阻容网络"], True
    if len(labels) == 1:
        return [_truncate(labels[0], 27)], False
    first = _truncate(labels[0], 23) + " →"
    rest = " → ".join(labels[1:])
    return [first, _truncate(rest, 27)], False


def _ordered_groups(rows: list[dict], module_order: list[str] | None) -> list[tuple[str, list[dict]]]:
    first_seen = {}
    for index, row in enumerate(rows):
        first_seen.setdefault(row["module"], index)
    order = module_order or []
    order_map = {name: index for index, name in enumerate(order)}
    modules = sorted(
        first_seen,
        key=lambda name: (order_map.get(name, len(order_map)), first_seen[name], name),
    )
    grouped = OrderedDict((module, []) for module in modules)
    for row in rows:
        grouped[row["module"]].append(row)
    for module_rows in grouped.values():
        module_rows.sort(key=lambda row: (
            _safe_ref_key(row["mcu"]), _safe_pin_key(row["mcu_pin"]),
            _safe_ref_key(row["connector"]), _safe_pin_key(row["connector_pin"]),
        ))
    return list(grouped.items())


def collect_rows(project_dir: Path, design, chains, rules: dict, module_resolver, module_order=None) -> list[dict]:
    """Build one row per unique connector/controller signal chain."""
    component_rules = rules.get("components", {}) or {}
    display_chains = m.active_signal_chains(design, chains)
    seen = set()
    rows = []
    for chain in display_chains:
        key = (
            chain.get("connector"), str(chain.get("connector_pin")),
            chain.get("mcu"), str(chain.get("mcu_pin")), chain.get("mcu_net"),
        )
        if key in seen:
            continue
        seen.add(key)
        module = module_resolver(chain.get("mcu_net", "")) or "其他"
        labels = []
        # trace_signal_chains stores the path from connector toward controller;
        # the diagram reads from controller toward connector, so reverse it.
        for ref in reversed(_active_refs(chain, component_rules)):
            label = functional_label(ref, component_rules.get(ref, {}), module, design)
            if label not in labels:
                labels.append(label)
        rows.append({
            "module": module,
            "mcu": chain.get("mcu", ""),
            "mcu_pin": str(chain.get("mcu_pin", "")),
            "mcu_pin_name": chain.get("mcu_pin_name", chain.get("mcu_pin", "")),
            "mcu_net": chain.get("mcu_net", ""),
            "connector": chain.get("connector", ""),
            "connector_pin": str(chain.get("connector_pin", "")),
            "connector_net": chain.get("connector_net", ""),
            "functions": labels,
        })
    rows.sort(key=lambda row: (
        _safe_ref_key(row["mcu"]), _safe_pin_key(row["mcu_pin"]),
        _safe_ref_key(row["connector"]), _safe_pin_key(row["connector_pin"]),
    ))
    return rows


def _render_panel(x: int, y: int, module: str, rows: list[dict]) -> tuple[str, int]:
    height = PANEL_HEADER_H + len(rows) * ROW_H + PANEL_BOTTOM_PAD
    parts = [
        f'<rect x="{x}" y="{y}" width="{PANEL_W}" height="{height}" rx="12" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<rect x="{x}" y="{y}" width="{PANEL_W}" height="40" rx="12" fill="#e2e8f0"/>',
        f'<rect x="{x}" y="{y + 28}" width="{PANEL_W}" height="12" fill="#e2e8f0"/>',
        _text(x + 16, y + 26, module, size=15, weight=700, fill=INK),
        _text(x + PANEL_W - 16, y + 25, f"{len(rows)} 条映射", size=11, fill=MUTED, anchor="end"),
    ]
    for index, row in enumerate(rows):
        row_y = y + PANEL_HEADER_H + index * ROW_H
        top = row_y + 6
        center_y = top + 22
        left_x = x + 15
        mid_x = left_x + 196 + 24
        right_x = mid_x + 315 + 24

        mcu_head = f"{row['mcu']}.{_short_pin(row['mcu_pin_name'])}"
        mcu_net = _truncate(row["mcu_net"], 27)
        connector_head = f"{row['connector']}.{row['connector_pin']}"
        connector_net = _truncate(row["connector_net"], 26)
        function_lines, is_direct = _function_lines(row["functions"])
        full_function = " → ".join(row["functions"]) if row["functions"] else "直连 / 阻容网络"

        parts.append(f'<g><title>{_esc(mcu_head)} · {_esc(row["mcu_net"])}</title>')
        parts.append(f'<rect x="{left_x}" y="{top}" width="196" height="44" rx="8" fill="{MCU_FILL}" stroke="{MCU_STROKE}" stroke-width="1.2"/>')
        parts.append(_multiline(left_x + 98, center_y, [mcu_head, mcu_net], size=11, weight=600, fill=INK, line_h=13))
        parts.append("</g>")

        fill = DIRECT_FILL if is_direct else CHIP_FILL
        stroke = DIRECT_STROKE if is_direct else CHIP_STROKE
        dash = ' stroke-dasharray="5 4"' if is_direct else ""
        parts.append(f'<g><title>{_esc(full_function)}</title>')
        parts.append(f'<rect x="{mid_x}" y="{top}" width="315" height="44" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="1.2"{dash}/>')
        parts.append(_multiline(mid_x + 157.5, center_y, function_lines, size=11, weight=600, fill=INK, line_h=13))
        parts.append("</g>")

        parts.append(f'<g><title>{_esc(connector_head)} · {_esc(row["connector_net"])}</title>')
        parts.append(f'<rect x="{right_x}" y="{top}" width="213" height="44" rx="8" fill="{CONN_FILL}" stroke="{CONN_STROKE}" stroke-width="1.2"/>')
        parts.append(_multiline(right_x + 106.5, center_y, [connector_head, connector_net], size=11, weight=600, fill=INK, line_h=13))
        parts.append("</g>")

        parts.append(f'<line x1="{left_x + 196}" y1="{center_y}" x2="{mid_x - 3}" y2="{center_y}" stroke="#64748b" stroke-width="1.8" marker-end="url(#arrow)"/>')
        parts.append(f'<line x1="{mid_x + 315}" y1="{center_y}" x2="{right_x - 3}" y2="{center_y}" stroke="#64748b" stroke-width="1.8" marker-end="url(#arrow)"/>')
    return "\n".join(parts), height


def render_svg(project_name: str, groups: list[tuple[str, list[dict]]]) -> str:
    layout = []
    col_y = [TOP_Y, TOP_Y]
    for index, (module, rows) in enumerate(groups):
        col = index % 2
        x = MARGIN + col * (PANEL_W + COL_GAP)
        panel, height = _render_panel(x, col_y[col], module, rows)
        layout.append(panel)
        col_y[col] += height + 18
    total_h = int(max(col_y) + 22)
    total_rows = sum(len(rows) for _, rows in groups)
    connectors = {f"{row['connector']}.{row['connector_pin']}" for _, rows in groups for row in rows}

    body = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{PAGE_W}" height="{total_h}" viewBox="0 0 {PAGE_W} {total_h}" role="img" aria-label="{_esc(project_name)} 系统框图">',
        '<metadata>Functional signal-chain diagram. Intermediate chip part numbers and reference designators are intentionally omitted.</metadata>',
        '<defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto" markerUnits="strokeWidth"><path d="M0,0 L8,4 L0,8 z" fill="#64748b"/></marker></defs>',
        f'<rect width="{PAGE_W}" height="{total_h}" fill="#f8fafc"/>',
        _text(MARGIN, 38, f"{project_name} · 系统框图", size=24, weight=700, fill=INK),
        _text(MARGIN, 62, "展示控制器管脚 → 芯片功能 → 连接器的信号关系；中间芯片仅标注功能，不显示位号和型号。", size=12, fill=MUTED),
        _text(PAGE_W - MARGIN, 38, f"{len(groups)} 个功能模块 · {total_rows} 条映射 · {len(connectors)} 个连接器管脚", size=12, weight=600, fill=MUTED, anchor="end"),
        f'<rect x="{MARGIN}" y="78" width="16" height="16" rx="4" fill="{MCU_FILL}" stroke="{MCU_STROKE}"/>',
        _text(MARGIN + 24, 90, "控制器/MCU 管脚", size=11, fill=MUTED),
        f'<rect x="{MARGIN + 170}" y="78" width="16" height="16" rx="4" fill="{CHIP_FILL}" stroke="{CHIP_STROKE}"/>',
        _text(MARGIN + 194, 90, "芯片功能", size=11, fill=MUTED),
        f'<rect x="{MARGIN + 286}" y="78" width="16" height="16" rx="4" fill="{CONN_FILL}" stroke="{CONN_STROKE}"/>',
        _text(MARGIN + 310, 90, "连接器 Pin", size=11, fill=MUTED),
        f'<rect x="{MARGIN + 432}" y="78" width="16" height="16" rx="4" fill="{DIRECT_FILL}" stroke="{DIRECT_STROKE}" stroke-dasharray="4 3"/>',
        _text(MARGIN + 456, 90, "直连 / 阻容网络", size=11, fill=MUTED),
        *layout,
        "</svg>",
    ]
    return "\n".join(body) + "\n"


def export_system_diagram(
    project_dir: Path,
    output_dir: Path | None = None,
    *,
    design=None,
    chains=None,
    module_resolver=None,
    module_order=None,
) -> Path:
    """Generate ``output/<project>_System_Block_Diagram.svg`` and return its path."""
    project = Path(project_dir).resolve()
    design = design or m.DesignData(project, (project / "io_profile.json").resolve())
    chains = chains if chains is not None else m.trace_signal_chains(design)
    if module_resolver is None:
        import export_pin_excel as excel

        excel.load_overrides(project)
        module_resolver = excel.module_of
        if module_order is None:
            module_order = excel.configured_module_order()
    rules = _rules_for(project)
    rows = collect_rows(project, design, chains, rules, module_resolver, module_order)
    groups = _ordered_groups(rows, module_order)
    project_name = str(design.profile.get("project", project.name))
    svg = render_svg(project_name, groups)
    out_dir = Path(output_dir) if output_dir else project / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{project.name}_System_Block_Diagram.svg"
    path.write_text(svg, encoding="utf-8")
    return path


def main() -> None:
    project = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path.cwd().resolve()
    path = export_system_diagram(project)
    print(f"saved: {path}")


if __name__ == "__main__":
    main()
