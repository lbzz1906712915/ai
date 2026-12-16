#!/usr/bin/env python3
"""Inventory PE files in the extracted Eclipse EP installer payload."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pefile
import dnfile

ROOT = Path(__file__).resolve().parents[1] / "extracted" / "cab"
OUT = Path(__file__).resolve().parent / "pe_manifest.json"

KEYWORDS = (
    "abr", "assr", "auditory", "brainstem", "evoked", "waveform", "wave",
    "peak", "latency", "mark", "average", "filter", "artifact", "reject",
    "bayesian", "algorithm", "analysis", "threshold", "response", "detector",
    "residual", "noise", "stimulus", "epoch", "sweep", "ecog", "vemp",
)


def utf16_strings(data: bytes) -> list[str]:
    out = []
    cur = bytearray()
    for i in range(0, len(data) - 1, 2):
        lo, hi = data[i], data[i + 1]
        if hi == 0 and 32 <= lo < 127:
            cur.append(lo)
        else:
            if len(cur) >= 4:
                out.append(cur.decode("ascii", "ignore"))
            cur.clear()
    if len(cur) >= 4:
        out.append(cur.decode("ascii", "ignore"))
    return out


def version_info(pe: pefile.PE) -> dict[str, str]:
    info: dict[str, str] = {}
    if not hasattr(pe, "FileInfo"):
        return info
    for entry in pe.FileInfo or []:
        for item in entry:
            if not hasattr(item, "StringTable"):
                continue
            for table in item.StringTable:
                for key, value in table.entries.items():
                    k = key.decode("utf-8", "ignore")
                    v = value.decode("utf-8", "ignore").strip()
                    if v:
                        info[k] = v
    return info


def native_meta(path: Path) -> dict:
    pe = pefile.PE(str(path), fast_load=True)
    pe.parse_data_directories(
        directories=[
            pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_EXPORT"],
            pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
        ]
    )
    exports = []
    if hasattr(pe, "DIRECTORY_ENTRY_EXPORT"):
        for sym in pe.DIRECTORY_ENTRY_EXPORT.symbols:
            if sym.name:
                exports.append(sym.name.decode("utf-8", "ignore"))
    imports = []
    if hasattr(pe, "DIRECTORY_ENTRY_IMPORT"):
        imports = [entry.dll.decode("utf-8", "ignore") for entry in pe.DIRECTORY_ENTRY_IMPORT]
    meta = {
        "machine": hex(pe.FILE_HEADER.Machine),
        "subsystem": pe.OPTIONAL_HEADER.Subsystem,
        "dll": bool(pe.FILE_HEADER.Characteristics & 0x2000),
        "version": version_info(pe),
        "exports": exports,
        "imports": imports,
    }
    pe.close()
    return meta


def dotnet_meta(path: Path) -> dict:
    pe = dnfile.dnPE(str(path))
    result: dict = {}
    if pe.net is None or pe.net.mdtables is None:
        return result
    asm = pe.net.mdtables.Assembly
    if asm and asm.rows:
        row = asm.rows[0]
        result["assembly"] = str(row.Name)
        result["assembly_version"] = f"{row.MajorVersion}.{row.MinorVersion}.{row.BuildNumber}.{row.RevisionNumber}"
    module = pe.net.mdtables.Module
    if module and module.rows:
        result["module"] = str(module.rows[0].Name)
    type_names = []
    types = pe.net.mdtables.TypeDef
    if types:
        for row in types.rows:
            ns = str(row.TypeNamespace or "")
            name = str(row.TypeName or "")
            type_names.append(f"{ns}.{name}" if ns else name)
    result["types"] = type_names
    result["type_count"] = len(type_names)
    pe.close()
    return result


def main() -> int:
    records = []
    for path in sorted(ROOT.iterdir()):
        if not path.is_file():
            continue
        try:
            with path.open("rb") as fh:
                magic = fh.read(2)
            if magic != b"MZ":
                continue
            record = {"file": path.name, "size": path.stat().st_size}
            try:
                pe = pefile.PE(str(path), fast_load=True)
                record["machine"] = hex(pe.FILE_HEADER.Machine)
                record["dll"] = bool(pe.FILE_HEADER.Characteristics & 0x2000)
                record["subsystem"] = pe.OPTIONAL_HEADER.Subsystem
                record["version"] = version_info(pe)
                pe.close()
            except Exception as exc:
                record["pe_error"] = repr(exc)
            try:
                net = dotnet_meta(path)
                if net:
                    record["dotnet"] = net
            except Exception as exc:
                record["dotnet_error"] = repr(exc)
            if "dotnet" not in record:
                try:
                    record["native"] = native_meta(path)
                except Exception as exc:
                    record["native_error"] = repr(exc)
            records.append(record)
        except Exception as exc:
            records.append({"file": path.name, "error": repr(exc)})

    OUT.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {OUT} ({len(records)} PE files)")

    for rec in records:
        text = json.dumps(rec, ensure_ascii=False).lower()
        hits = [k for k in KEYWORDS if k in text]
        if not hits:
            continue
        name = (
            rec.get("version", {}).get("OriginalFilename")
            or rec.get("version", {}).get("InternalName")
            or rec.get("dotnet", {}).get("assembly")
            or rec.get("dotnet", {}).get("module")
            or rec["file"]
        )
        print(f"{name:50} {rec['size']:>10}  {','.join(hits[:8])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
