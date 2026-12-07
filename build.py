"""Build a separate test UKI from this laptop's verified SSDT and stock UKI."""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


STOCK_SSDT = "ace26b8f01388275d6e18994e6291db22d5b2781037023a4d5cf92ee29524b41"
# This unsigned Omarchy UKI has .initrd as its last section.
STOCK_UKI = "9eea32ba88791c1f6349922e02ac422c3dd3fe9685f5c91e2d367d9b7839f046"
AML_PATH = Path("kernel/firmware/acpi/IgfxSsdt.aml")

# If (PDRD () == Zero) { If (VDDE == One) { VDDE = Zero; Sleep (500) } }
PANEL_BLOCK = bytes.fromhex("a0 1a 93 50 44 52 44 00 a0 12 93 56 44 44 45 01 "
                            "70 00 56 44 44 45 5b 22 0b f4 01")
METHOD_OFFSETS = (0x2CF, 0x2B33)  # _DOD and GLID in the hash-pinned table


def patched_table(stock):
    if hashlib.sha256(stock).hexdigest() != STOCK_SSDT:
        raise ValueError("Unsupported SSDT. Expected the original WU2/G BIOS 1.61 IgfxSsdt.")
    table = bytearray(stock)
    for offset in METHOD_OFFSETS:
        end = offset + len(PANEL_BLOCK)
        if table[offset:end] != PANEL_BLOCK:
            raise ValueError("Reviewed AML block does not match.")
        # Equal-length AML Noops preserve all surrounding package lengths.
        table[offset:end] = b"\xa3" * len(PANEL_BLOCK)
    table[24:28] = (0x3001).to_bytes(4, "little")
    table[9] = 0
    table[9] = -sum(table) % 256
    return table


def build(ssdt, uki, output):
    table = patched_table(ssdt.read_bytes())
    if os.path.lexists(output):
        raise ValueError(f"Output already exists: {output}")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp)
        # Snapshot before hashing so a concurrent kernel update cannot swap our input.
        source = stage / "stock.efi"
        shutil.copyfile(uki, source)
        with source.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != STOCK_UKI:
                raise ValueError("Unsupported UKI. Review the new boot image before building.")
        aml = stage / AML_PATH
        aml.parent.mkdir(parents=True)
        aml.write_bytes(table)
        members = [*reversed(AML_PATH.parents), AML_PATH]
        paths = [p for p in members if p != Path(".")]
        for path in paths:
            (stage / path).chmod(0o644 if path == AML_PATH else 0o755)
            os.utime(stage / path, (0, 0))
        initrd = stage / "test.initrd"
        with initrd.open("wb") as stream:
            subprocess.run(["cpio", "--create", "--format=newc", "--owner=0:0",
                            "--reproducible", "--quiet"], cwd=stage, check=True,
                           input="".join(f"{p}\n" for p in paths).encode(), stdout=stream)
        # Supplying a separate output prevents objcopy from rewriting its input.
        original = stage / "stock.initrd"
        stub = stage / "without-initrd.efi"
        subprocess.run(["objcopy", "--dump-section", f".initrd={original}",
                        "--remove-section", ".initrd", source, stub], check=True)
        with initrd.open("ab") as new, original.open("rb") as old:
            shutil.copyfileobj(old, new)
        result = stage / "test.efi"
        # Re-add at the pinned UKI's original VMA so PE VirtualSize grows too.
        subprocess.run(["objcopy", "--add-section", f".initrd={initrd}",
                        "--change-section-vma", ".initrd=0x14f2a4000",
                        "--set-section-flags", ".initrd=contents,alloc,load,readonly,data",
                        stub, result], check=True)
        extracted = stage / "check.initrd"
        subprocess.run(["objcopy", "--dump-section", f".initrd={extracted}",
                        result, stage / "scratch.efi"], check=True)
        with initrd.open("rb") as expected, extracted.open("rb") as actual:
            if hashlib.file_digest(expected, "sha256").digest() != hashlib.file_digest(actual, "sha256").digest():
                raise ValueError("UKI verification failed: embedded initrd differs.")
        result.chmod(0o600)
        os.link(result, output)  # Publish a complete image; never replace an existing file.


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("ssdt", "uki", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        build(args.ssdt, args.uki, args.output)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
