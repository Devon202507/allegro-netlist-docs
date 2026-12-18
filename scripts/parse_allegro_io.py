#!/usr/bin/env python3
"""Parse Allegro pstx netlist and BOM inputs into reusable topology data.

The tool is evidence-first: component values, pin numbers and net names come only
from the provided files. Interface classifications are rule-based inferences and
are explicitly labelled in generated documents.
"""

from __future__ import annotations

import argparse
import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable



MCU_RE = re.compile(r"^U\d+$", re.I)
CONNECTOR_RE = re.compile(r"^(J|CN|P|PLUG)\d+$", re.I)
REF_SPLIT_RE = re.compile(r"\s*,\s*")
NOT_POPULATED_RE = re.compile(r"DNP|DNI|NO\s*POP|NOT\s*POP|Value_DNM|\bNM\b", re.I)
SUSPECTED_NOT_POPULATED_RE = re.compile(r"^\bNOP$", re.I)
PROPERTY_RE = re.compile(r"^\s*([A-Z0-9_]+)=('.*');\s*$")
STRIP_QUOTES_RE = re.compile(r"^'|'$")


@dataclass
class PartRecord:
    ref: str
    library_part: str
    footprint: str = ""
    value: str = ""
    description: str = ""
    manufacturer_part: str = ""
    manufacturer: str = ""
    remark: str = ""
    populated: str = "UNKNOWN"


def clean_value(value: object) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.lower() in {"nan", "none"} else text


def unquote(value: str) -> str:
    return STRIP_QUOTES_RE.sub("", value)


def ref_sort_key(ref: str):
    match = re.match(r"([A-Z]+)(\d+)$", ref, re.I)
    if not match:
        return (ref.upper(), -1)
    return (match.group(1).upper(), int(match.group(2)))


def pin_sort_key(value: str):
    match = re.match(r"^(\d+)", str(value))
    if match:
        return (0, int(match.group(1)), str(value))
    return (1, 0, str(value))


def parse_resistance_ohms(text: str):
    normalized = str(text or "").strip()
    match = re.match(r"^([0-9]+(?:\.[0-9]+)?)(k|K|m|M)?(?:R|Ω|ohm)?$", normalized)
    if not match:
        return None
    value = float(match.group(1))
    if match.group(2) in {"k", "K"}:
        value *= 1e3
    elif match.group(2) in {"m", "M"}:
        value *= 1e6
    return value


def parse_capacitance_farads(text: str):
    normalized = str(text or "").replace(" ", "")
    match = re.match(r"^([0-9]+(?:\.[0-9]+)?)(p|P|n|N|u|U|μ|µ)?[fF]?$", normalized)
    if not match:
        return None
    value = float(match.group(1))
    scale = {
        "p": 1e-12, "P": 1e-12, "n": 1e-9, "N": 1e-9,
        "u": 1e-6, "U": 1e-6, "μ": 1e-6, "µ": 1e-6,
    }.get(match.group(2), 1e-6)
    return value * scale


def parse_pstxchip(path: Path):
    primitives = {}
    current = None
    in_pins = False
    pin_name = None
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        primitive_match = re.match(r"^primitive '(.+)';$", line)
        if primitive_match:
            current = {"primitive": unquote(primitive_match.group(1)), "pins": {}, "body": {}}
            primitives[current["primitive"]] = current
            in_pins = False
            pin_name = None
            continue
        if current is None:
            continue
        if line == "pin":
            in_pins = True
            pin_name = None
            continue
        if line in {"end_pin;", "body", "end_body;", "end_primitive;"}:
            in_pins = False
            pin_name = None
            continue
        pin_start = re.match(r"^'(.+)':$", line)
        if in_pins and pin_start:
            pin_name = unquote(pin_start.group(1))
            current["pins"].setdefault(pin_name, [])
            continue
        property_match = PROPERTY_RE.match(line)
        if property_match:
            key, value = property_match.group(1), unquote(property_match.group(2))
            if in_pins and pin_name and key == "PIN_NUMBER":
                numbers = [item.strip() for item in value.strip("()").split(",") if item.strip()]
                current["pins"][pin_name].extend(numbers)
            elif not in_pins:
                current["body"][key] = value
    return primitives


def parse_pstxprt(path: Path, primitives):
    parts = {}
    current_ref = None
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        part_match = re.match(r"^([A-Za-z]+\d+)\s+'(.+)':;$", line)
        if part_match:
            current_ref = part_match.group(1)
            primitive = unquote(part_match.group(2))
            primitive_data = primitives.get(primitive, {"pins": {}, "body": {}})
            parts[current_ref] = PartRecord(
                ref=current_ref,
                library_part=primitive,
                footprint=primitive_data["body"].get("JEDEC_TYPE", ""),
                value=primitive_data["body"].get("VALUE", ""),
            )
            continue
        if current_ref is None:
            continue
        property_match = PROPERTY_RE.match(line)
        if property_match:
            key = property_match.group(1).lower()
            value = unquote(property_match.group(2))
            if hasattr(parts[current_ref], key):
                setattr(parts[current_ref], key, value)
    return parts


def parse_pstxnet(path: Path):
    nets = {}
    pin_to_net = {}
    net_physical = {}
    current_net = None
    current_ref = None
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if line == "NET_NAME":
            current_net = None
            current_ref = None
            continue
        if current_net is None:
            net_match = re.match(r"^'(.+)'$", line)
            if net_match:
                current_net = unquote(net_match.group(1))
                nets[current_net] = {}
            continue
        node_match = re.match(r"^NODE_NAME\s+(\S+)\s+(.+)$", line)
        if node_match:
            current_ref = node_match.group(1)
            current_pin = unquote(node_match.group(2).strip())
            nets[current_net][current_ref] = ""
            if current_pin:
                pin_to_net[(current_ref, current_pin)] = current_net
                # Remember the physical pin for this member so consumers can
                # iterate every physical pin of a part, not just one name.
                net_physical.setdefault(current_net, {})[current_ref] = []
                net_physical[current_net][current_ref].append(current_pin)
            continue
        if current_ref is not None and line.startswith("'"):
            pin_name = unquote(line.split(":", 1)[0])
            nets[current_net][current_ref] = pin_name
            # Parts with repeated pin names (e.g. a quad optocoupler with four
            # "C" pins) collapse under a name key, so the physical-pin key
            # written above is the authoritative one for those.
            pin_to_net.setdefault((current_ref, pin_name), current_net)
    return nets, pin_to_net, net_physical


def load_bom(path: Path):
    import openpyxl
    workbook = openpyxl.load_workbook(path, data_only=True, read_only=True)
    sheet = workbook[workbook.sheetnames[0]]
    rows = sheet.iter_rows(values_only=True)
    try:
        headers = [clean_value(cell) for cell in next(rows)]
    except StopIteration:
        return {}
    aliases = {
        "ref": {"Part Reference", "RefDes", "Reference Designator"},
        "value": {"Value", "VALUE"},
        "description": {"Description", "ERP_Name"},
        "footprint": {"PCB Footprint", "Footprint"},
        "manufacturer_part": {"Manufacturer Part", "MPN"},
        "manufacturer": {"Manufacturer", "Mfr"},
        "remark": {"备注", "Remark", "Notes"},
    }
    output = {}
    for row in rows:
        record = {header: clean_value(value) for header, value in zip(headers, row) if header}
        ref_text = next((record[key] for key in aliases["ref"] if key in record), "")
        if not ref_text:
            continue
        for ref in REF_SPLIT_RE.split(ref_text):
            ref = ref.strip()
            if not ref:
                continue
            merged = {}
            for target, names in aliases.items():
                merged[target] = next((record[name] for name in names if record.get(name)), "")
            population_text = " ".join(str(merged.get(key, "")) for key in {"description", "value", "remark"})
            if NOT_POPULATED_RE.search(population_text):
                population = "NOT_POPULATED"
            elif SUSPECTED_NOT_POPULATED_RE.search(merged.get("value", "")):
                population = "SUSPECTED_NOT_POPULATED"
            elif population_text.strip():
                population = "POPULATED"
            else:
                population = "UNKNOWN"
            merged["populated"] = population
            output[ref] = merged
    workbook.close()
    return output


class DesignData:
    def __init__(self, project_dir: Path, profile_path: Path | None):
        self.project_dir = project_dir
        self.allegro_dir = self._resolve_netlist_dir(project_dir, None)
        self.chip_path = self._first_existing(
            self.allegro_dir,
            ("pstxchip.dat", "pstchip.dat"),
        )
        self.prt_path = self.allegro_dir / "pstxprt.dat"
        self.net_path = self.allegro_dir / "pstxnet.dat"
        if not all(path.is_file() for path in (self.chip_path, self.prt_path, self.net_path)):
            missing = ", ".join(path.name for path in (self.chip_path, self.prt_path, self.net_path) if not path.is_file())
            raise FileNotFoundError(f"Missing required Allegro file(s): {missing}")
        bom_candidates = sorted(project_dir.glob("*.xlsx")) + sorted(project_dir.glob("*.csv"))
        self.bom_path = bom_candidates[0] if bom_candidates else None
        self.profile = json.loads(profile_path.read_text(encoding="utf-8")) if profile_path else {}
        self.primitives = parse_pstxchip(self.chip_path)
        self.parts = parse_pstxprt(self.prt_path, self.primitives)
        self.nets, self.pin_to_net, self.net_physical = parse_pstxnet(self.net_path)
        bom = load_bom(self.bom_path) if self.bom_path and self.bom_path.suffix.lower() == ".xlsx" else {}
        part_data = {}
        for ref, part in self.parts.items():
            row = bom.get(ref, {})
            value = row.get("value") or part.value
            populated = row.get("populated", "UNKNOWN")
            if populated == "UNKNOWN" and SUSPECTED_NOT_POPULATED_RE.search(value):
                populated = "SUSPECTED_NOT_POPULATED"
            part_data[ref] = {
                "ref": ref,
                "library_part": part.library_part,
                "footprint": row.get("footprint") or part.footprint,
                "value": value,
                "description": row.get("description") or part.description,
                "manufacturer_part": row.get("manufacturer_part", ""),
                "manufacturer": row.get("manufacturer", ""),
                "remark": row.get("remark", ""),
                "populated": populated,
            }
        self.part_data = part_data

    @staticmethod
    def _resolve_netlist_dir(project_dir: Path, netlist_dir: Path | None):
        if netlist_dir is not None:
            return netlist_dir.resolve()
        candidates = [project_dir / "allegro", project_dir]
        for candidate in candidates:
            if (any((candidate / name).is_file() for name in ("pstxchip.dat", "pstchip.dat"))
                    and all((candidate / name).is_file() for name in ("pstxprt.dat", "pstxnet.dat"))):
                return candidate.resolve()
        return candidates[0]

    @staticmethod
    def _first_existing(directory: Path, names: Iterable[str]):
        for name in names:
            path = directory / name
            if path.is_file():
                return path
        return directory / names[0]

    def _merge_bom(self, bom):
        output = {}
        for ref, part in self.parts.items():
            row = bom.get(ref, {})
        value = row.get("value") or part.value
        populated = row.get("populated", "UNKNOWN")
        if populated == "UNKNOWN" and SUSPECTED_NOT_POPULATED_RE.search(value):
            populated = "SUSPECTED_NOT_POPULATED"
            output[ref] = {
                "ref": ref,
                "library_part": part.library_part,
                "footprint": row.get("footprint") or part.footprint,
                "value": value,
                "description": row.get("description") or part.description,
                "manufacturer_part": row.get("manufacturer_part", ""),
                "manufacturer": row.get("manufacturer", ""),
                "remark": row.get("remark", ""),
                "populated": populated,
            }
        return output

    def physical_pins(self, ref: str):
        part = self.parts.get(ref)
        if not part:
            return {}
        primitive = self.primitives.get(part.library_part, {})
        physical = {}
        for pin_name, numbers in primitive.get("pins", {}).items():
            for number in numbers:
                if number not in {"", "0"}:
                    physical.setdefault(number, pin_name)
        return physical

    def net_for_physical_pin(self, ref: str, physical_pin: str):
        # Physical-pin key is authoritative for parts with duplicate pin names.
        by_number = self.pin_to_net.get((ref, physical_pin))
        if by_number:
            return by_number
        pin_name = self.physical_pins(ref).get(physical_pin)
        if pin_name is None:
            return None
        if (ref, pin_name) in self.pin_to_net:
            return self.pin_to_net[(ref, pin_name)]
        # Handles physical pin used as schematic pin label in some libraries.
        return self.pin_to_net.get((ref, physical_pin))

    def mcu_refs(self):
        configured = self.profile.get("mcu_refs", [])
        if configured:
            return [ref for ref in configured if ref in self.parts]
        candidates = []
        for ref, data in self.part_data.items():
            text = " ".join([data["value"], data["description"], data["manufacturer_part"]]).upper()
            if MCU_RE.match(ref) and any(token in text for token in ("MCU", "GD32", "STM32")):
                candidates.append(ref)
        return sorted(set(candidates), key=ref_sort_key)

    def connector_refs(self):
        configured = self.profile.get("connector_refs", [])
        if configured:
            return [ref for ref in configured if ref in self.parts]
        return sorted((ref for ref in self.parts if CONNECTOR_RE.match(ref)), key=ref_sort_key)


def classify_signal(net, members, part_data):
    text = str(net).upper()
    if text == "NC":
        return "未连接"
    if text in {"GND", "GND2", "GND_ISO", "GND_ISO2", "GND_SIGNAL", "GND_PRI"}:
        return "GND"
    if "ETH_" in text or text.startswith("P6_ETH"):
        return "Ethernet RMII/差分"
    if "_ADC" in text:
        return "ADC 模拟输入"
    if any(token in text for token in ("VBAT", "VDD", "VCC", "+3V", "+5V", "+12V", "+24V", "VBUS", "VIN")):
        return "电源/模拟量"
    member_text = " ".join(part_data.get(ref, {}).get("value", "").upper() for ref in members)
    if "RS485" in text or ("485" in member_text and any(token in text for token in ("_A", "_B"))):
        return "RS-485 差分"
    if "CAN" in text or "CAN" in member_text:
        return "CAN"
    if any(token in text for token in ("UART", "TX", "RX", "RS232")):
        return "UART/RS-232"
    if any(token in text for token in ("SPI", "SCK", "MOSI", "MISO", "NSS")):
        return "SPI"
    if any(token in text for token in ("I2C", "SDA", "SCL")):
        return "I2C"
    if any(token in text for token in ("PWM", "TIMER", "LED")):
        return "PWM/LED"
    return "数字/混合信号（依据网络名推论）"


def infer_direction(net, pin_name):
    name = str(net).upper()
    pin = pin_name.upper()
    if any(token in name for token in ("TX", "MOSI", "SCK", "SCL", "DE", "EN", "CTRL", "OUT", "LED")):
        return "MCU 输出或控制（推论）"
    if any(token in name for token in ("RX", "MISO", "CHK", "DET", "IN", "ADC")):
        return "MCU 输入或检测（推论）"
    if any(token in pin for token in ("TX", "MOSI", "SCK", "SCL")):
        return "MCU 输出或控制（推论）"
    if any(token in pin for token in ("RX", "MISO", "ADC")):
        return "MCU 输入或检测（推论）"
    return "方向【待确认】"


def classify_connector_signal(net, members, part_data, overrides=None):
    text = net.upper()
    # Project-authored classification wins outright.
    for key, value in (overrides or {}).items():
        if key.endswith("*"):
            if text.startswith(key[:-1]):
                return value
        elif key in text:
            return value
    if text in {"GND", "GND2", "GND_ISO", "GND_ISO2", "GND_SIGNAL", "GND_PRI", "PE", "AGND", "ISO_GND"}:
        return "GND"
    if text.startswith(("+", "VBAT", "VDD", "VCC", "VCC30", "VREF")):
        return "PWR 电源"
    signal_type = classify_signal(net, members, part_data)
    if signal_type == "未连接":
        return "未连接"
    if signal_type == "GND":
        return "GND"
    if "_COM" in text or text.endswith("_GND"):
        return "公共端/回流（不映射 MCU）"
    if "_CHG_IN" in text or "_VBUS_SENSE" in text:
        return "AI-电压输入（分压采样）"
    if text in {"COM_TX", "COM_RX"}:
        return "CAN/RS-232 复用（见选焊配置）"
    if "_RS232" in text and any(k in text for k in ("EXT", "ALT", "OPT")):
        return "RS-485/RS-232 复用（见选焊配置）"
    if "RS485" in text:
        return "RS485-A/B（A/B 物理极性【需人工复核】）"
    if "CAN" in text:
        return "CAN-H/L"
    if "RS232" in text or any(token in text for token in ("TX", "RX")):
        return "UART/RS-232"
    if signal_type == "电源/模拟量":
        return "PWR/AI（具体类型【待确认】）"
    if "DI" in text or "IN" in text:
        return "DI（光耦隔离输入，24V）"
    if "DO" in text or "DOUT" in text:
        return "DO（SSR/PNP 输出【需人工复核极性】）"
    return signal_type


def component_brief(ref, data):
    value = data.get("value") or "【待确认】"
    part = data.get("manufacturer_part") or data.get("description") or "【待确认】"
    populated = data.get("populated", "UNKNOWN")
    status = "" if populated == "POPULATED" else "；装配状态【待确认】"
    return f"{ref} ({part}, {value}){status}"


def connected_devices(design, net, exclude_ref):
    members = {} if str(net).upper() == "NC" else design.nets.get(net, {})
    return [
        {
            "ref": ref,
            "pin": pin,
            "part": design.part_data.get(ref, {}).get("manufacturer_part")
            or design.part_data.get(ref, {}).get("value")
            or "",
            "value": design.part_data.get(ref, {}).get("value", ""),
            "populated": design.part_data.get(ref, {}).get("populated", "UNKNOWN"),
        }
        for ref, pin in sorted(members.items(), key=lambda item: ref_sort_key(item[0]))
        if ref != exclude_ref
    ]


def format_device_evidence(devices, max_items=12):
    if not devices:
        return ""
    preferred = []
    for item in devices:
        ref = item["ref"]
        if ref.startswith(("U", "Q", "J", "D", "X", "Y")):
            preferred.append(item)
    if not preferred:
        preferred = devices
    selected = preferred[:max_items]
    result = ", ".join(
        f"{item['ref']}.{item['pin']}({item['part']})"
        + ("【NOP，疑似不装配】" if item.get("populated") == "SUSPECTED_NOT_POPULATED" else "")
        for item in selected
    )
    if len(preferred) > max_items:
        result += f"，另有 {len(preferred) - max_items} 个同类器件见 JSON"
    if len(devices) > len(preferred):
        result += f"；另有 {len(devices) - len(preferred)} 个无源/结构器件见 JSON"
    return result


def generate_mcu_topology(design):
    result = {}
    for mcu_ref in design.mcu_refs():
        pins = []
        for physical_pin, default_name in sorted(design.physical_pins(mcu_ref).items(), key=lambda item: pin_sort_key(item[0])):
            net = design.net_for_physical_pin(mcu_ref, physical_pin)
            members = design.nets.get(net, {})
            pins.append({
                "pin": physical_pin,
                "default_pin_name": default_name,
                "net": net or "【待确认】",
                "assigned_function": infer_direction(net or "", default_name),
                "signal_type": classify_signal(net or "", members, design.part_data),
                "connected_devices": connected_devices(design, net, mcu_ref),
            })
        result[mcu_ref] = {
            "part": design.part_data.get(mcu_ref, {}),
            "pin_count": len(pins),
            "pins": pins,
        }
    return result


def _signal_type_overrides(design):
    rules_path = design.project_dir / "signal_chain_rules.json"
    if not rules_path.exists():
        return {}
    rules = json.loads(rules_path.read_text(encoding="utf-8"))
    return rules.get("signal_types", {})


def generate_connector_topology(design):
    result = {}
    for ref in design.connector_refs():
        pins = []
        for physical_pin, default_name in sorted(design.physical_pins(ref).items(), key=lambda item: pin_sort_key(item[0])):
            net = design.net_for_physical_pin(ref, physical_pin)
            members = design.nets.get(net, {})
            pins.append({
                "pin": physical_pin,
                "pin_name": default_name,
                "net": net or "【待确认】",
                "electrical_type": classify_connector_signal(net or "", members, design.part_data, _signal_type_overrides(design)),
                "connected_devices": connected_devices(design, net, ref),
            })
        result[ref] = {
            "part": design.part_data.get(ref, {}),
            "pin_count": len(pins),
            "pins": pins,
        }
    return result


def _two_pin_resistor_next(design, ref, pin, usable_net):
    """Signal can pass through a 2-pin passive (R/FB/L) unless the far side is power/ground."""
    if not re.fullmatch(r"[RFL]\d+", ref):
        return []
    pins = design.physical_pins(ref)
    if set(pins.values()) != {"1", "2"}:
        return []
    other = "2" if pin == "1" else "1" if pin == "2" else None
    if other is None:
        return []
    other_net = design.pin_to_net.get((ref, other))
    return [(ref, other, other_net)] if usable_net(other_net) else []


# Generic pin-name based conduction rules. Each entry maps a pin-name pattern to
# the pin-name patterns that are conductively coupled inside the same device.
# These let the tracer cross transistors, logic gates, optocouplers and SSRs
# without requiring a hand-written channel list for every part.
GENERIC_PIN_CHANNELS = [
    # BJT: base couples to collector/emitter in both directions.
    (re.compile(r"^(B|BASE)$", re.I), re.compile(r"^(C|COLLECTOR|E|EMITTER)$", re.I)),
    (re.compile(r"^(C|COLLECTOR)$", re.I), re.compile(r"^(B|BASE)$", re.I)),
    (re.compile(r"^(E|EMITTER)$", re.I), re.compile(r"^(B|BASE)$", re.I)),
    # MOSFET: gate couples to drain/source in both directions. Power-only
    # outputs (e.g. braking resistor) are excluded via power_only_pins instead.
    (re.compile(r"^(G|GATE)$", re.I), re.compile(r"^(D\d*|DRAIN|S\d*|SOURCE)$", re.I)),
    (re.compile(r"^(D\d*|DRAIN|S\d*|SOURCE)$", re.I), re.compile(r"^(G|GATE)$", re.I)),
    # Logic inverter/buffer: input A -> output Y (same channel index).
    (re.compile(r"^(\d+)A$", re.I), re.compile(r"^(\d+)Y$", re.I), "pair"),
    (re.compile(r"^(\d+)Y$", re.I), re.compile(r"^(\d+)A$", re.I), "pair"),
    # Optocoupler / SSR: LED side A/K couples to output C/E or D1/D2.
    (re.compile(r"^(A|ANODE)$", re.I), re.compile(r"^(C|COLLECTOR|D1|D2|E|EMITTER)$", re.I)),
    (re.compile(r"^(K|CATHODE)$", re.I), re.compile(r"^(C|COLLECTOR|D1|D2|E|EMITTER)$", re.I)),
    # Reverse direction for opto/SSR output side -> LED side.
    (re.compile(r"^(D1|D2|C|COLLECTOR)$", re.I), re.compile(r"^(A|ANODE|K|CATHODE)$", re.I)),
    (re.compile(r"^(E|EMITTER)$", re.I), re.compile(r"^(A|ANODE|K|CATHODE)$", re.I)),
    # RS-485 / CAN transceiver: only cross between the bus side and the logic
    # side. Never cross A<->B or CANH<->CANL, which would fan out across the
    # whole differential bus and produce false MCU mappings.
    (re.compile(r"^(A|B|CANH|CANL)$", re.I), re.compile(r"^(DI|TXD|RO|RXD)$", re.I)),
    (re.compile(r"^(DI|TXD)$", re.I), re.compile(r"^(A|CANH)$", re.I)),
    (re.compile(r"^(RO|RXD)$", re.I), re.compile(r"^(A|CANH)$", re.I)),
    # Comparator / op-amp: inputs couple to output.
    (re.compile(r"^(IN\d*[+-]|\+|-|IN\+|IN-)$", re.I), re.compile(r"^(OUT\d*|OUT)$", re.I)),
    # RS-232 transceiver: match channel number (T1IN<->T1OUT, R2IN<->R2OUT).
    (re.compile(r"^T(\d+)IN$", re.I), re.compile(r"^T(\d+)OUT$", re.I), "pair"),
    (re.compile(r"^T(\d+)OUT$", re.I), re.compile(r"^T(\d+)IN$", re.I), "pair"),
    (re.compile(r"^R(\d+)IN$", re.I), re.compile(r"^R(\d+)OUT$", re.I), "pair"),
    (re.compile(r"^R(\d+)OUT$", re.I), re.compile(r"^R(\d+)IN$", re.I), "pair"),
]


def generic_channel_peers(ref, pin_name, design):
    """Return same-device pin names conductively coupled to `pin_name`, by pin-name semantics."""
    peers = []
    pins = list(design.physical_pins(ref).values())
    for src_re, dst_re, *mode in GENERIC_PIN_CHANNELS:
        match = src_re.match(pin_name)
        if not match:
            continue
        for candidate in pins:
            if candidate == pin_name:
                continue
            dst_match = dst_re.match(candidate)
            if not dst_match:
                continue
            # For numbered gates (1A/1Y), require the channel index to match.
            if mode and mode[0] == "pair" and match.groups() and match.group(1) != dst_match.group(1):
                continue
            peers.append(candidate)
    return list(dict.fromkeys(peers))


def _explicit_channel_peers(design, component_rules, ref, pin):
    """Resolve explicit channels, returning physical pin numbers.

    Channel entries may be written as pin names ("VI1") or as physical pin
    numbers ("16"). Parts with repeated pin names (a quad optocoupler with four
    "C" pins) can only be told apart by physical number, so when the rule is
    written with numbers the result stays a number, and when it is written
    with names it is translated to the physical number of that name.
    """
    rule = component_rules.get(ref)
    if not rule:
        return []
    physical_to_name = design.physical_pins(ref)
    name_to_number = {}
    for number, name in physical_to_name.items():
        name_to_number.setdefault(name, number)
    current = {pin}
    if pin in physical_to_name:
        current.add(physical_to_name[pin])
    if pin in name_to_number:
        current.add(name_to_number[pin])
    peers = []
    for left, right in rule.get("channels", []):
        for me, other in ((left, right), (right, left)):
            if me not in current:
                continue
            peers.append(other)
    # Normalise to physical numbers where possible.
    return list(dict.fromkeys(name_to_number.get(p, p) for p in peers))


def trace_signal_chains(design, max_depth=12, max_chains_per_pin=12):
    """Trace connector-to-controller signal paths.

    Crossing rules are intentionally conservative: a net boundary can only be
    crossed through (a) an explicitly configured component channel, or (b) a
    generic pin-name conduction rule (transistor, logic gate, optocoupler, SSR,
    transceiver, comparator). Power, ground and NC nets are never traversed.
    """
    rules_path = design.project_dir / "signal_chain_rules.json"
    rules = json.loads(rules_path.read_text(encoding="utf-8")) if rules_path.exists() else {}
    component_rules = rules.get("components", {})
    exclude_nets = set(rules.get("exclude_nets", []))
    no_map_pins = {tuple(item) for item in rules.get("no_map_pins", [])}
    power_only_pins = {tuple(item) for item in rules.get("power_only_pins", [])}
    controller_refs = set(design.profile.get("controller_refs", design.mcu_refs()))
    blocked_nets = {
        "GND", "GND2", "GND_SIGNAL", "GND_PRI", "GND_ISO", "GND_ISO2", "NC",
        "VDDA_ETH", "VDDCR", "VDDIO", "VDD", "VCC", "VCCA", "VCCIO",
    } | exclude_nets
    # Only pure power rails are blocked. Signal nets that merely start with
    # "BAT" (e.g. BAT_RS232_TX, BAT_SW+) must remain traceable.
    power_prefixes = ("+3V", "+5V", "+12V", "+24V", "+V_", "+VDD", "+VCC", "VBAT")

    def usable_net(net):
        if not net or net in blocked_nets:
            return False
        return not str(net).upper().startswith(power_prefixes)

    def node(ref, pin, net):
        return {
            "ref": ref,
            "pin": pin,
            "net": net,
            "value": design.part_data.get(ref, {}).get("value", ""),
            "populated": design.part_data.get(ref, {}).get("populated", "UNKNOWN"),
        }

    def is_unpopulated(ref):
        return design.part_data.get(ref, {}).get("populated") in {"SUSPECTED_NOT_POPULATED", "NOT_POPULATED"}

    def crossing_peers(ref, pin_number):
        explicit = _explicit_channel_peers(design, component_rules, ref, pin_number)
        if explicit or ref in component_rules:
            return explicit
        pin_name = design.physical_pins(ref).get(pin_number, pin_number)
        return generic_channel_peers(ref, pin_name, design)

    chains = []
    for connector_ref in design.connector_refs():
        for physical_pin, pin_name in sorted(design.physical_pins(connector_ref).items(), key=lambda item: pin_sort_key(item[0])):
            connector_net = design.net_for_physical_pin(connector_ref, physical_pin)
            if not usable_net(connector_net) or (connector_ref, physical_pin) in no_map_pins | power_only_pins:
                continue
            found = []
            # Queue items: (device ref, physical pin, pin name, current net, path nodes, visited crossings)
            queue = [(connector_ref, physical_pin, pin_name, connector_net, [], frozenset())]
            while queue:
                ref, number, pin, current_net, path, crossed = queue.pop(0)
                if len(path) > max_depth * 2:
                    continue
                if ref in controller_refs:
                    found.append({
                        "connector": connector_ref,
                        "connector_pin": physical_pin,
                        "connector_net": connector_net,
                        "mcu": ref,
                        "mcu_pin": number,
                        "mcu_pin_name": pin,
                        "mcu_net": current_net,
                        "path": path,
                    })
                    continue
                members = design.net_physical.get(current_net) or {
                    r: [p] for r, p in design.nets.get(current_net, {}).items()
                }
                path_nodes = {(item["ref"], item["pin"]) for item in path}
                for member_ref in sorted(members, key=ref_sort_key):
                    member_numbers = list(dict.fromkeys(members[member_ref])) or [""]
                    for member_number in sorted(member_numbers, key=pin_sort_key):
                        if (member_ref, member_number) in path_nodes:
                            continue
                        member_name = design.physical_pins(member_ref).get(member_number, member_number)
                        if member_ref in controller_refs:
                            queue.append((member_ref, member_number, member_name, current_net, path + [node(member_ref, member_name, current_net)], crossed))
                            continue
                        if is_unpopulated(member_ref):
                            continue
                        for next_ref, next_pin, next_net in _two_pin_resistor_next(design, member_ref, member_number, usable_net):
                            if next_net in exclude_nets:
                                continue
                            signature = (next_ref, next_pin, next_net)
                            if signature in crossed or (next_ref, next_pin) in path_nodes:
                                continue
                            queue.append((next_ref, next_pin, next_pin, next_net, path + [node(member_ref, member_name, current_net), node(next_ref, next_pin, next_net)], crossed | {signature}))
                        for peer in crossing_peers(member_ref, member_number):
                            # Explicit rules yield a physical number; generic
                            # name rules yield a pin name, which is expanded to
                            # every physical pin carrying it.
                            if peer in design.physical_pins(member_ref):
                                peer_numbers = [peer]
                            else:
                                peer_numbers = [num for num, nm in design.physical_pins(member_ref).items() if nm == peer]
                            for peer_number in peer_numbers:
                                peer_name = design.physical_pins(member_ref).get(peer_number, peer)
                                peer_net = design.pin_to_net.get((member_ref, peer_number)) or design.pin_to_net.get((member_ref, peer_name))
                                if not usable_net(peer_net):
                                    continue
                                if peer_net in exclude_nets:
                                    continue
                                signature = (member_ref, peer_number, peer_net)
                                if signature in crossed or (member_ref, peer_number) in path_nodes:
                                    continue
                                queue.append((member_ref, peer_number, peer_name, peer_net, path + [node(member_ref, member_name, current_net), node(member_ref, peer_name, peer_net)], crossed | {signature}))
            # De-duplicate identical connector/mcu mappings, keep the shortest path.
            unique = {}
            for chain in found:
                key = (chain["mcu"], chain["mcu_pin"], chain["mcu_net"])
                if key not in unique or len(chain["path"]) < len(unique[key]["path"]):
                    unique[key] = chain
            chains.extend(list(unique.values())[:max_chains_per_pin])
    return sorted(chains, key=lambda c: (ref_sort_key(c["connector"]), pin_sort_key(c["connector_pin"]), c["mcu"], pin_sort_key(c["mcu_pin"])))


def markdown_escape(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def adc_calculation(net, connected, part_data, voltage):
    if "ADC" not in str(net).upper():
        return ""
    resistors = []
    capacitors = []
    for item in connected:
        ref = item["ref"]
        data = part_data.get(ref, {})
        value = data.get("value", "")
        if ref.startswith("R") and ref[1:].isdigit():
            resistance = parse_resistance_ohms(value)
            if resistance is not None:
                resistors.append((ref, resistance, value))
        elif ref.startswith("C") and ref[1:].isdigit():
            capacitance = parse_capacitance_farads(value)
            if capacitance is not None:
                capacitors.append((ref, capacitance, value))
    if not resistors:
        return "公式：VADC=Vsource×Rlow/(Rhigh+Rlow)。网络中未识别到可解析阻值，【待确认】。"
    details = [f"网络成员电阻：{', '.join(f'{ref}={value}' for ref, _, value in sorted(resistors))}。"]
    if len(resistors) >= 2:
        sorted_resistors = sorted(resistors, key=lambda item: item[1], reverse=True)
        high, low = sorted_resistors[0], sorted_resistors[1]
        ratio = low[1] / (high[1] + low[1])
        details.append(
            f"若 Rhigh={high[0]}({high[2]})、Rlow={low[0]}({low[2]})，分压比={ratio:.6g}；"
            f"Vsource={'【待确认】' if voltage is None else voltage}，VADC={'【待确认】' if voltage is None else round(voltage * ratio, 6)}。"
        )
    else:
        details.append("仅识别一颗电阻，无法唯一确定分压结构，【待确认】。")
    if capacitors:
        cap = capacitors[0]
        details.append(f"滤波电容候选：{cap[0]}={cap[2]}。")
        if len(resistors) >= 2:
            sorted_resistors = sorted(resistors, key=lambda item: item[1], reverse=True)
            high, low = sorted_resistors[0], sorted_resistors[1]
            r_parallel = high[1] * low[1] / (high[1] + low[1])
            fc = 1 / (2 * math.pi * r_parallel * cap[1])
            details.append(f"若该电容接 ADC 节点，按 R=Rhigh∥Rlow={r_parallel:.6g}Ω 计算 fc=1/(2πRC)={fc:.6g}Hz。")
        else:
            details.append("等效 R 缺失，fc 无法计算，【待确认】。")
    return " ".join(details) + " 网络只给出并列连接，串并联方向【需人工复核】。"


def render_mcu_markdown(project, topology, sources, part_data, voltages, signal_chains, active_chains):
    lines = [f"# MCU 管脚与硬件电路说明（{project}）", "", "## 生成范围与证据", ""]
    lines.extend(f"- {source}" for source in sources)
    lines.extend([
        "",
        "> 引脚号、默认引脚名、网络名和器件值来自源文件；功能方向、接口类型、分压/滤波归属为规则推论。BOM 未提供 DNP/DNI/Populate 字段，装配状态默认【待确认】。",
        "",
    ])
    for mcu_ref, block in topology.items():
        part = block["part"]
        lines.extend([
            f"## {mcu_ref}", "",
            f"- 型号：{part.get('value') or part.get('manufacturer_part') or '【待确认】'}",
            f"- 引脚数：{block['pin_count']}",
            f"- 封装：{part.get('footprint') or '【待确认】'}", "",
            "| Pin | 默认引脚名 | 网络 | 分配功能与方向 | 接口/总线类型 | 对外连接器映射 | 后端器件证据 |",
            "|---:|---|---|---|---|---|---|",
        ])
        for pin in block["pins"]:
            devices = format_device_evidence(pin["connected_devices"]) or "【待确认】"
            connected_chains = chains_for_mcu(active_chains, mcu_ref, pin["net"])
            all_connected_chains = chains_for_mcu(signal_chains, mcu_ref, pin["net"])
            if connected_chains:
                chain_text = "；".join(format_mapping(chain) for chain in connected_chains)
            elif all_connected_chains:
                chain_text = "；".join(format_mapping(chain) + "（当前选焊未启用）" for chain in all_connected_chains)
            else:
                chain_text = "未追踪到端到端映射"
            lines.append(f"| {pin['pin']} | {markdown_escape(pin['default_pin_name'])} | {markdown_escape(pin['net'])} | {markdown_escape(pin['assigned_function'])} | {markdown_escape(pin['signal_type'])} | {markdown_escape(chain_text)} | {markdown_escape(devices)} |")
        lines.extend(["", "### 计算与设计说明", ""])
        for pin in block["pins"]:
            calculation = adc_calculation(pin["net"], pin["connected_devices"], part_data, voltages.get(pin["net"]))
            if calculation:
                lines.append(f"- **{mcu_ref}.{pin['pin']} / {pin['net']}**：{calculation}")
        lines.append("")
    lines.extend([
        "## 需硬件工程师人工复核清单", "",
        "1. UART/SPI/I2C/CAN/ADC 的复用选择需结合固件配置确认。",
        "2. ADC 分压电阻的串并联方向、源电压和滤波电容节点归属。",
        "3. 485/RS-232/CAN 的收发器方向控制、终端电阻和隔离地归属。",
        "4. 网表日志中 U12.40、U14.36、U14.53、U14.54 的 No_connect 标记被忽略并实际连接，需确认设计意图。",
        "5. 所有装配状态【待确认】的可选器件。",
        "6. 网表库值 `NOP` 按“疑似不装配”处理；若为不装配位，需确认其对串联、并联、跳线和默认上下拉状态的实际影响。",
        "",
    ])
    return "\n".join(lines) + "\n"


def chains_for_mcu(signal_chains, mcu_ref, mcu_net):
    return [chain for chain in signal_chains if chain["mcu"] == mcu_ref and chain["mcu_net"] == mcu_net]


def format_mapping(chain):
    return f"{chain['connector']}.{chain['connector_pin']}@{chain['connector_net']} ↔ {chain['mcu']}.{chain['mcu_pin']}@{chain['mcu_net']}"


PROJECT_NOTES = {}


def _project_note(ref, pin, net):
    """Return project-authored explanatory text for an unmapped connector pin.

    Resolves rules["connector_notes"] entries in this order:
      1. ("<ref>", "<pin>") exact match
      2. "<ref>" per-connector text
      3. net-name substring match
    Returns an empty string when nothing matches, letting generic handling run.
    """
    if not PROJECT_NOTES:
        return ""
    text = str(net).upper()
    exact = PROJECT_NOTES.get("by_pin", {}).get(f"{ref}.{pin}")
    if exact:
        return exact
    per_ref = PROJECT_NOTES.get("by_ref", {}).get(ref)
    if per_ref:
        return per_ref
    for token, note in PROJECT_NOTES.get("by_net", {}).items():
        if token.upper() in text:
            return note
    return ""


def fallback_mapping(ref, pin, connected_devices, net):
    devices = [item["ref"] for item in connected_devices]
    text = str(net).upper()
    if text in {"GND", "GND2", "GND_SIGNAL", "GND_PRI", "GND_ISO", "GND_ISO2", "NC"} or text.startswith(("+3V", "+5V", "+12V", "+24V", "+V_", "VBAT")):
        return "电源/地或未连接，不映射 MCU I/O"
    if "_COM" in text:
        return "公共端/回流，不映射 MCU"
    # Power-stage outputs (braking resistor, pre-driver signals) never map to MCU I/O.
    if text in {"BRAKE+", "BRAKE-", "BRAKE_OUT+", "BRAKE_OUT-"} or text.startswith(("GATE_", "PREDRV_")):
        return "功率级输出（功率通路），不映射 MCU I/O"
    # Optional project hook: keep one place for board-specific explanatory text.
    note = _project_note(ref, pin, net)
    if note:
        return note
    if any(device.startswith("J") for device in devices):
        peers = [device for device in devices if device.startswith("J") and device != ref]
        if peers:
            return f"无 MCU 直控映射；与 {', '.join(peers)} 交叉/并联"
    if devices:
        return f"无 MCU 直控映射；后端器件 {', '.join(devices[:6])}"
    return "无 MCU 直控映射"


def active_signal_chains(design, signal_chains):
    rules_path = design.project_dir / "signal_chain_rules.json"
    if not rules_path.exists():
        return signal_chains
    rules = json.loads(rules_path.read_text(encoding="utf-8"))
    global PROJECT_NOTES
    PROJECT_NOTES = rules.get("connector_notes", {}) or {}
    excluded_refs = set()
    for rule in rules.get("selections", {}).values():
        active_option = None
        for option in rule.get("options", []):
            required = option.get("required_populated", [])
            excluded = option.get("expected_not_populated", [])
            required_ok = bool(required) and all(design.part_data.get(ref, {}).get("populated") == "POPULATED" for ref in required)
            excluded_ok = bool(excluded) and all(design.part_data.get(ref, {}).get("populated") in {"SUSPECTED_NOT_POPULATED", "NOT_POPULATED"} for ref in excluded)
            if required_ok and excluded_ok:
                active_option = option
                break
        if active_option is None:
            continue
        for option in rule.get("options", []):
            if option is active_option:
                continue
            excluded_refs.update(option.get("required_populated", []))
    return [chain for chain in signal_chains if not any(ref in excluded_refs for ref in (item["ref"] for item in chain["path"]))]


def chain_implementation(chains, design):
    """One-line circuit summary for a connector↔MCU chain.

    Priority: (1) a project-authored `group_mappings` entry keyed by
    "REF.PIN", (2) the component `type` declared in signal_chain_rules.json,
    (3) a generic fallback. Refdes-specific logic is deliberately avoided so
    the summary stays correct on a different board.
    """
    if not chains:
        return "电路实现【待确认】"
    rules_path = design.project_dir / "signal_chain_rules.json"
    rules = json.loads(rules_path.read_text(encoding="utf-8")) if rules_path.exists() else {}
    group = rules.get("group_mappings", {})
    comp_types = {ref: rule.get("type", "") for ref, rule in rules.get("components", {}).items()}

    texts = []
    for chain in chains:
        key = f"{chain['connector']}.{chain['connector_pin']}"
        if key in group:
            texts.append(group[key])
            continue
        refs = [item["ref"] for item in chain["path"]]
        # Summarise by the most informative active device in the path.
        types = [comp_types[r] for r in refs if comp_types.get(r)]
        if types:
            texts.append("经 " + " / ".join(dict.fromkeys(types)))
            continue
        passives = [r for r in refs if re.fullmatch(r"[RFL]\d+", r)]
        if passives:
            texts.append("直接或经串联电阻连接")
        else:
            texts.append("直连")
    return "；".join(dict.fromkeys(texts)) if texts else "电路实现【待确认】"


def connector_polarity(net):
    text = str(net).upper()
    if text == "NC":
        return "物理或逻辑未连接。"
    if "GND" in text:
        return "参考地/回流路径；接线前确认隔离地归属。"
    if "RS485" in text and text.endswith("_A"):
        return "推论为 A 线；与连接器丝印/线束定义【需人工复核】。"
    if "RS485" in text and text.endswith("_B"):
        return "推论为 B 线；与连接器丝印/线束定义【需人工复核】。"
    if "CAN" in text and "H" in text:
        return "CAN 高位线；终端电阻和位速率【待确认】。"
    if "CAN" in text and "L" in text:
        return "CAN 低位线；终端电阻和位速率【待确认】。"
    if "TX" in text:
        return "发送信号；与外部设备的 TX/RX 交叉关系【需人工复核】。"
    if "RX" in text:
        return "接收信号；与外部设备的 TX/RX 交叉关系【需人工复核】。"
    return "极性/接线【待确认】。"


def format_signal_chain(chain):
    path_items = [item for item in chain["path"] if item["ref"] != chain["mcu"]]
    path_text = " → ".join(
        f"{item['ref']}.{item['pin']}@{item['net']}"
        + ("【NOP，疑似不装配】" if item.get("populated") == "SUSPECTED_NOT_POPULATED" else "")
        + (f"({item['value']})" if item.get("value") else "")
        for item in path_items
    )
    if not path_text:
        path_text = "直接同网络连接"
    return f"{chain['connector']}.{chain['connector_pin']}@{chain['connector_net']} → {path_text} → {chain['mcu']}.{chain['mcu_pin']}@{chain['mcu_net']}"


def render_selection_rules(design):
    rules_path = design.project_dir / "signal_chain_rules.json"
    if not rules_path.exists():
        return []
    rules = json.loads(rules_path.read_text(encoding="utf-8"))
    lines = ["## 选焊配置与当前路径", ""]
    for key, rule in rules.get("selections", {}).items():
        lines.extend([
            f"### {rule.get('name', key)}", "",
            "| 选项 | 当前状态 | 映射 | 实现 | 切换条件 |",
            "|---|---|---|---|---|",
        ])
        for option in rule.get("options", []):
            required = option.get("required_populated", [])
            excluded = option.get("expected_not_populated", [])
            populated = [design.part_data.get(ref, {}).get("populated", "UNKNOWN") for ref in required]
            not_populated = [design.part_data.get(ref, {}).get("populated", "UNKNOWN") for ref in excluded]
            all_required = bool(required) and all(status in {"POPULATED"} for status in populated)
            all_excluded = bool(excluded) and all(status in {"SUSPECTED_NOT_POPULATED", "NOT_POPULATED"} for status in not_populated)
            current = "当前默认" if all_required and all_excluded else "可选"
            if not required:
                current = "【待确认】"
            required_text = "、".join(f"{ref}={status}" for ref, status in zip(required, populated)) or "【待确认】"
            excluded_text = "、".join(f"{ref}={status}" for ref, status in zip(excluded, not_populated)) or "【待确认】"
            switch = f"需 {required_text}；同时 {excluded_text}"
            lines.append(f"| {option.get('name')} | {current} | {option.get('mapping', '')} | {option.get('implementation', '')} | {markdown_escape(switch)} |")
        lines.append("")
    return lines


def render_connector_markdown(project, topology, sources, signal_chains, design):
    display_chains = active_signal_chains(design, signal_chains)
    lines = [f"# 对外连接器电气接口定义（{project}）", "", "## 生成范围与证据", ""]
    lines.extend(f"- {source}" for source in sources)
    lines.extend([
        "",
        "> Pin 序号、网络名和连接器件来自网表；端口电气类型基于网络名、器件型号和直接网络成员分类，属推论。NPN/PNP、RS-485 A/B、干接点/光耦输入未由网表唯一表达，必须按复核清单确认。",
        "",
    ])
    for ref, block in topology.items():
        part = block["part"]
        lines.extend([
            f"## {ref}", "",
            f"- 连接器/料号：{part.get('manufacturer_part') or part.get('value') or '【待确认】'}",
            f"- 描述：{part.get('description') or '【待确认】'}",
            f"- Pin 数：{block['pin_count']}",
            "- 额定电流/电压：以 BOM 描述为准；未包含的字段【待确认】", "",
            "| Pin | 信号名称/线束定义 | 端口电气类型 | MCU 管脚映射 | 电路实现摘要 | 极性与接线说明 |",
            "|---:|---|---|---|---|---|",
        ])
        for pin in block["pins"]:
            devices = format_device_evidence(pin["connected_devices"]) or "【待确认】"
            connected_chains = [chain for chain in display_chains if chain["connector"] == ref and chain["connector_pin"] == pin["pin"]]
            chain_text = "；".join(dict.fromkeys(format_mapping(chain) for chain in connected_chains)) or fallback_mapping(ref, pin["pin"], pin["connected_devices"], pin["net"])
            implementation = chain_implementation(connected_chains, design)
            lines.append(f"| {pin['pin']} | {markdown_escape(pin['net'])} | {markdown_escape(pin['electrical_type'])} | {markdown_escape(chain_text)} | {markdown_escape(implementation)} | {markdown_escape(connector_polarity(pin['net']))} |")
        lines.append("")
    lines.extend(render_selection_rules(design))
    lines.extend([
        "## 需硬件工程师人工复核清单", "",
        "1. DO 输出的 NPN/PNP/推挽结构、低边/高边驱动和外部供电要求。",
        "2. DI 输入的干接点、有源光耦输入、有效电平和上拉/下拉归属。",
        "3. RS-485 A/B 与连接器物理丝印对应关系，以及 DE/RE 方向控制。",
        "4. CAN H/L 终端电阻、位速率和总线共模范围。",
        "5. 电源引脚输入范围、保险丝/线径与连接器额定电流匹配。",
        "6. ADC/AI 分压串并联方向、参考电压和滤波电容节点归属。",
        "7. 所有装配状态【待确认】的器件。",
        "8. 网表库值 `NOP` 按“疑似不装配”处理；若为不装配位，需确认其对串联、并联、跳线和默认上下拉状态的实际影响。",
        "",
    ])
    lines.extend([
        "## 连接器-MCU 映射摘要", "",
        "> 中间网络和器件路径保留在 `signal_chains.json`，本节仅显示对外端口到 MCU 管脚的映射。", "",
    ])
    for chain in signal_chains:
        lines.append(f"- {format_mapping(chain)}")
    lines.append("")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description="Parse Allegro pstx netlist and BOM inputs")
    parser.add_argument("project_dir", nargs="?", default=".", type=Path)
    parser.add_argument("--profile", type=Path, default=None)
    parser.add_argument("--mcu-refs", default=None, help="Comma-separated refs, e.g. U12,U14")
    parser.add_argument("--connector-refs", default=None, help="Comma-separated refs or prefixes")
    parser.add_argument("--bom", type=Path, default=None)
    parser.add_argument("--netlist-dir", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, default=None)
    args = parser.parse_args()

    project_dir = args.project_dir.resolve()
    profile_path = (args.profile or project_dir / "io_profile.json").resolve()
    if not profile_path.exists():
        profile_path = None
    design = DesignData(project_dir, profile_path)
    if args.bom:
        design.bom_path = args.bom.resolve()
        bom = load_bom(design.bom_path)
        design.part_data = design._merge_bom(bom)
    if args.netlist_dir:
        design.allegro_dir = DesignData._resolve_netlist_dir(project_dir, args.netlist_dir)
        design.chip_path = DesignData._first_existing(design.allegro_dir, ("pstxchip.dat", "pstchip.dat"))
        design.prt_path = design.allegro_dir / "pstxprt.dat"
        design.net_path = design.allegro_dir / "pstxnet.dat"
        design.primitives = parse_pstxchip(design.chip_path)
        design.parts = parse_pstxprt(design.prt_path, design.primitives)
        design.nets, design.pin_to_net, design.net_physical = parse_pstxnet(design.net_path)
        bom = load_bom(design.bom_path) if design.bom_path and design.bom_path.suffix.lower() == ".xlsx" else {}
        part_data = {}
        for ref, part in design.parts.items():
            row = bom.get(ref, {})
            value = row.get("value") or part.value
            populated = row.get("populated", "UNKNOWN")
            if populated == "UNKNOWN" and SUSPECTED_NOT_POPULATED_RE.search(value):
                populated = "SUSPECTED_NOT_POPULATED"
            part_data[ref] = {
                "ref": ref,
                "library_part": part.library_part,
                "footprint": row.get("footprint") or part.footprint,
                "value": value,
                "description": row.get("description") or part.description,
                "manufacturer_part": row.get("manufacturer_part", ""),
                "manufacturer": row.get("manufacturer", ""),
                "remark": row.get("remark", ""),
                "populated": populated,
            }
        design.part_data = part_data
    if args.mcu_refs:
        refs = [ref.strip() for ref in args.mcu_refs.split(",") if ref.strip()]
        design.profile["mcu_refs"] = refs
    if args.connector_refs:
        refs = [ref.strip() for ref in args.connector_refs.split(",") if ref.strip()]
        design.profile["connector_refs"] = refs

    mcu_topology = generate_mcu_topology(design)
    connector_topology = generate_connector_topology(design)
    signal_chains = trace_signal_chains(design)
    output_dir = (args.output_dir or project_dir / "output").resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "mcu_topology.json").write_text(json.dumps(mcu_topology, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output_dir / "connector_topology.json").write_text(json.dumps(connector_topology, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output_dir / "signal_chains.json").write_text(json.dumps(signal_chains, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    sources = [
        f"网表：{design.net_path}",
        f"器件表：{design.prt_path}",
        f"库定义：{design.chip_path}",
    ]
    if design.bom_path:
        sources.append(f"BOM：{design.bom_path}")
    for pdf in sorted(project_dir.glob("*.pdf")):
        sources.append(f"辅助 PDF：{pdf.name}（仅交叉参考，不作为数值来源）")
    project = design.profile.get("project", project_dir.name)
    active_chains = active_signal_chains(design, signal_chains)
    mcu_markdown = render_mcu_markdown(project, mcu_topology, sources, design.part_data, design.profile.get("reference_voltage_by_net", {}), signal_chains, active_chains)
    connector_markdown = render_connector_markdown(project, connector_topology, sources, signal_chains, design)
    (output_dir / "MCU_Pin_Hardware.md").write_text(mcu_markdown, encoding="utf-8")
    (output_dir / "Connector_Electrical_Interface.md").write_text(connector_markdown, encoding="utf-8")
    print(f"MCU refs: {', '.join(mcu_topology)}")
    print(f"Connector refs: {', '.join(connector_topology)}")
    print(f"Signal chains: {len(signal_chains)}")
    print(f"Output: {output_dir}")


if __name__ == "__main__":
    main()
