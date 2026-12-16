#!/usr/bin/env python3
"""Static inspection of the managed EP core assembly."""
from __future__ import annotations

import json
from pathlib import Path

import dnfile
from dncil.cil.body.reader import read_method_body_from_bytes

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "extracted" / "cab" / "_D9D77DB787E1F817220391E0D09838FC.DB01667D67AC41ACA14CF865CB44E3B4"
OUT = Path(__file__).resolve().parent / "epcore_report.json"

KEY_TYPES = {
    "BayesianAverage",
    "BayesianAverage2",
    "ComplexFftAverage",
    "FmpiAverage",
    "GenericWeightedAverage",
    "NormalAverage",
    "CorrelationAnalyzer",
    "HighLowPassFilter",
    "HighLowPassFirFilter",
    "MergedRejection",
    "SweepCounting",
    "HotellingT2Algorithm",
    "HotellingT2Statistics",
    "PValueCalculator",
    "TestCorrectedAlphaCalculator",
    "FmpiDetector",
    "FmpISingleChannelDetector",
    "MergeWaveforms",
    "NarrowBandLatency",
    "SingleEpTest",
    "EpMeasurement",
    "FmpiAnalyzer",
}


def body_size(pe: dnfile.dnPE, rva: int) -> int:
    if not rva:
        return 0
    first = pe.get_data(rva, 1)[0]
    if first & 3 == 2:
        return 1 + (first >> 2)
    header = pe.get_data(rva, 12)
    header_size = ((int.from_bytes(header[0:2], "little") >> 12) & 0xF) * 4
    code_size = int.from_bytes(header[4:8], "little")
    return header_size + code_size


def main() -> int:
    pe = dnfile.dnPE(str(TARGET))
    md = pe.net.mdtables

    asm = md.Assembly.rows[0]
    report: dict = {
        "file": TARGET.name,
        "size": TARGET.stat().st_size,
        "assembly": str(asm.Name),
        "assembly_version": f"{asm.MajorVersion}.{asm.MinorVersion}.{asm.BuildNumber}.{asm.RevisionNumber}",
        "module": str(md.Module.rows[0].Name),
        "types": len(md.TypeDef.rows),
        "methods": len(md.MethodDef.rows),
        "fields": len(md.Field.rows),
        "resources": [],
        "references": [],
        "git": {},
        "key_types": {},
    }

    if md.ManifestResource is not None:
        for row in md.ManifestResource.rows:
            report["resources"].append({"name": str(row.Name), "offset": row.Offset})

    if md.AssemblyRef is not None:
        for row in md.AssemblyRef.rows:
            report["references"].append(f"{row.Name} {row.MajorVersion}.{row.MinorVersion}.{row.BuildNumber}.{row.RevisionNumber}")

    for t in md.TypeDef.rows:
        if str(t.TypeName) != "GitVersionInformation":
            continue
        idx = md.TypeDef.rows.index(t) + 1
        for field_idx in t.FieldList:
            field = field_idx.row
            value = getattr(field, "Constant", None)
            if value is not None:
                value = getattr(value, "Value", value)
            report["git"][str(field.Name)] = value

    for t in md.TypeDef.rows:
        name = str(t.TypeName)
        if name not in KEY_TYPES:
            continue
        methods = []
        for method_idx in t.MethodList:
            method = method_idx.row
            if not method.Rva:
                continue
            methods.append(
                {
                    "name": str(method.Name),
                    "rva": method.Rva,
                    "il_bytes": body_size(pe, method.Rva),
                    "static": bool(method.Flags.mdStatic),
                }
            )
        report["key_types"][name] = {
            "namespace": str(t.TypeNamespace),
            "methods": methods,
        }

    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "key_types"}, ensure_ascii=False, indent=2))
    print("\nKEY TYPES")
    for name, info in report["key_types"].items():
        print(f"\n{info['namespace']}.{name} ({len(info['methods'])} IL methods)")
        for m in info["methods"]:
            print(f"  {m['name']:<45} {m['il_bytes']:>6} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
