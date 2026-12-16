#!/usr/bin/env python3
"""Dump IL of selected assemblies to readable text with token resolution."""
from __future__ import annotations

import sys
from pathlib import Path

import dnfile
from dncil.cil.body.reader import read_method_body_from_bytes
from dncil.clr.token import Token, StringToken

ROOT = Path(__file__).resolve().parents[1]
OUTDIR = Path(__file__).resolve().parent / "il"


def table_name(token: Token) -> str:
    return str(token.table) if hasattr(token, "table") else "?"


class Resolver:
    def __init__(self, pe: dnfile.dnPE):
        self.pe = pe
        self.md = pe.net.mdtables
        self.us = pe.net.user_strings
        self._cache: dict = {}

    def user_string(self, offset: int) -> str | None:
        try:
            raw = self.us.get(offset)
            if isinstance(raw, bytes):
                return raw[:-1].decode("utf-8", "replace") if raw.endswith(b"\x00") else raw.decode("utf-8", "replace")
            if hasattr(raw, "value"):
                return str(raw.value)
            return str(raw)
        except Exception:
            return None

    def resolve(self, token: Token) -> str:
        key = (token.table, token.rid)
        if key in self._cache:
            return self._cache[key]
        try:
            name = self._resolve(token)
        except Exception as exc:  # noqa: BLE001
            name = f"<{token.table}:{token.rid} {exc.__class__.__name__}>"
        self._cache[key] = name
        return name

    def _type_name(self, row) -> str:
        ns = str(getattr(row, "TypeNamespace", "") or "")
        nm = str(getattr(row, "TypeName", "") or "")
        return f"{ns}.{nm}" if ns else nm

    def _resolve(self, token: Token) -> str:
        table = str(token.table)
        rows = getattr(self.md, table)
        if rows is None:
            return f"<{table}:{token.rid}>"
        idx = token.rid
        if idx <= 0 or idx > len(rows.rows):
            return f"<{table}:{token.rid}>"
        row = rows.rows[idx - 1]
        if table == "TypeDef":
            return self._type_name(row)
        if table == "TypeRef":
            ns = str(getattr(row, "TypeNamespace", "") or "")
            nm = str(getattr(row, "TypeName", "") or "")
            scope = ""
            try:
                scope = str(row.ResolutionScope.row.Name) + "!"
            except Exception:
                pass
            return f"{scope}{ns}.{nm}" if ns else f"{scope}{nm}"
        if table in ("MethodDef", "MemberRef", "Field", "Property"):
            nm = str(row.Name)
            parent = ""
            try:
                if table == "MemberRef":
                    parent = self._resolve(row.Class.token) if hasattr(row.Class, "token") else str(row.Class.row.TypeName)
                elif table == "MethodDef":
                    parent = self._type_name(row.Class.row) if hasattr(row, "Class") and row.Class else ""
            except Exception:
                parent = ""
            return f"{parent}.{nm}" if parent else nm
        if table == "MethodSpec":
            return self._resolve(row.Method.token)
        if table == "Field":
            return str(row.Name)
        if table == "StandAloneSig":
            return "<sig>"
        return f"<{table}:{token.rid}>"


def const_rows(pe: dnfile.dnPE) -> dict[int, tuple[str, str]]:
    md = pe.net.mdtables
    out = {}
    if md.Constant is None:
        return out
    for row in md.Constant.rows:
        parent = row.Parent
        try:
            if hasattr(parent, "row"):
                p = parent.row
                tid = len(md.TypeDef.rows) + 1 if False else None
            else:
                p = parent
        except Exception:
            continue
        break
    return out


def type_name(row) -> str:
    ns = str(getattr(row, "TypeNamespace", "") or "")
    nm = str(getattr(row, "TypeName", "") or "")
    return f"{ns}.{nm}" if ns else nm


def body_of(pe: dnfile.dnPE, rva: int) -> bytes:
    data = pe.get_data(rva, 1)
    first = data[0]
    if first & 3 == 2:
        size = 1 + (first >> 2)
    else:
        header = pe.get_data(rva, 12)
        hs = ((int.from_bytes(header[0:2], "little") >> 12) & 0xF) * 4
        cs = int.from_bytes(header[4:8], "little")
        size = hs + cs
    return pe.get_data(rva, size)


def dump(asm_path: Path, out_path: Path, type_filter) -> None:
    pe = dnfile.dnPE(str(asm_path))
    res = Resolver(pe)
    md = pe.net.mdtables
    lines = [f"# {asm_path.name}", ""]

    for t in md.TypeDef.rows:
        full = type_name(t)
        if not type_filter(full):
            continue
        lines.append(f"## type {full}")
        for fidx in t.FieldList:
            f = fidx.row
            try:
                sig = str(f.Signature).replace("\n", " ")
            except Exception:
                sig = "?"
            lines.append(f"field {f.Name} : {sig}")
        lines.append("")
        for midx in t.MethodList:
            m = midx.row
            sig = ""
            try:
                sig = str(m.Signature).replace("\n", " ")
            except Exception:
                sig = "?"
            flags = []
            if m.Flags.mdStatic:
                flags.append("static")
            if m.Flags.mdPublic:
                flags.append("public")
            if m.Flags.mdPrivate:
                flags.append("private")
            lines.append(f"method {m.Name} ({' '.join(flags)}) rva=0x{m.Rva:X}")
            lines.append(f"  sig: {sig}")
            if not m.Rva:
                lines.append("  <no body>")
                lines.append("")
                continue
            try:
                body = read_method_body_from_bytes(body_of(pe, m.Rva))
            except Exception as exc:  # noqa: BLE001
                lines.append(f"  <body error {exc}>")
                lines.append("")
                continue
            for insn in body.instructions:
                op = insn.opcode.name
                operand = insn.operand
                if isinstance(operand, Token):
                    text = res.resolve(operand)
                elif isinstance(operand, StringToken):
                    text = repr(res.user_string(operand.value))
                elif operand is None:
                    text = ""
                else:
                    text = str(operand)
                lines.append(f"  {insn.offset:04X}: {op:<12} {text}".rstrip())
            lines.append("")
    out_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"{asm_path.name}: {len(lines)} lines -> {out_path.name}")


def main() -> int:
    OUTDIR.mkdir(exist_ok=True)
    targets = sys.argv[2:] or None
    groups = {
        "EpCore": ("Demant.PlatformInternal.EpCore.dll", lambda n: n.startswith("Demant.PlatformInternal.EpCore")),
        "EpCore2": ("Demant.PlatformInternal.EpCore.dll", lambda n: not n.startswith("Demant.PlatformInternal.EpCore") and not n.startswith("Microsoft")),
        "Era": ("Math.ERA.dll", lambda n: True),
        "Assr": ("Assr.dll", lambda n: True),
        "OAE": ("OAE.dll", lambda n: True),
        "HardwareControl": ("Demant.PlatformInternal.Interface.HardwareControl.dll", lambda n: "Abr" in n or "Analy" in n or "Ep" in n),
        "DemantTools": ("Demant.PlatformInternal.Tools.dll", lambda n: "Filter" in n or "Math" in n or "Statistics" in n),
    }
    for key, (dll, filt) in groups.items():
        if targets and key not in targets:
            continue
        path = Path(__file__).resolve().parent / "named" / dll
        if not path.exists():
            print(f"missing {dll}")
            continue
        dump(path, OUTDIR / f"{key}.il.txt", filt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
