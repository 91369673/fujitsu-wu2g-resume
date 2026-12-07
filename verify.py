"""Independently check a built test UKI against its original UKI and SSDT."""

import argparse
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import tempfile


def sections(image):
    listing = subprocess.check_output(["objdump", "-h", image], text=True).splitlines()
    result = {}
    with image.open("rb") as stream:
        for index, line in enumerate(listing):
            match = re.match(r"^\s*\d+\s+(\S+)\s+(\w+)\s+(\w+)\s+\w+\s+(\w+)", line)
            if match:
                name, size, address, offset = match.groups()
                stream.seek(int(offset, 16))
                size = int(size, 16)
                data = stream.read(size)
                assert len(data) == size and name not in result
                result[name] = (int(address, 16), listing[index + 1].strip(), data)
    return result


def pe_header(image):
    listing = subprocess.check_output(["objdump", "-p", image], text=True)
    fields = {}
    for name in ("AddressOfEntryPoint", "ImageBase", "SectionAlignment", "SizeOfImage"):
        match = re.search(rf"^{name}\s+([a-fA-F0-9]+)$", listing, re.M)
        assert match, f"Missing PE header field: {name}"
        fields[name] = int(match[1], 16)
    return fields


def disassemble(table, stem, temp, iasl):
    aml = temp / (stem + ".aml")
    aml.write_bytes(table)
    subprocess.run([iasl, "-d", aml], capture_output=True, check=True)
    dsl = aml.with_suffix(".dsl").read_text()
    dsl = re.sub(r"/\*.*?\*/|//[^\n]*", "", dsl, flags=re.S)
    return "".join(dsl.split())


def verify(stock_table, stock_image, test_image, iasl):
    old, new = sections(stock_image), sections(test_image)
    assert old.keys() == new.keys() and {".initrd", ".cmdline", ".linux"} <= old.keys()
    old_addr, old_flags, original = old.pop(".initrd")
    new_addr, new_flags, patched = new.pop(".initrd")
    assert old == new, "A section outside .initrd changed"
    assert new_flags == old_flags
    assert new_addr == old_addr and len(patched) > len(original) and patched.endswith(original)
    stock_header, test_header = pe_header(stock_image), pe_header(test_image)
    stock_header.pop("SizeOfImage")
    image_size = test_header.pop("SizeOfImage")
    assert stock_header == test_header, "PE entry point, base address or alignment changed"
    alignment = test_header["SectionAlignment"]
    end = new_addr - test_header["ImageBase"] + len(patched)
    assert image_size == (end + alignment - 1) // alignment * alignment
    prefix = patched[:len(patched) - len(original)]
    assert prefix.startswith(b"070701") and len(prefix) % 512 == 0
    entries = subprocess.check_output(["bsdtar", "-tf", "-"], input=prefix).splitlines()
    path = b"kernel/firmware/acpi/IgfxSsdt.aml"
    assert [name.rstrip(b"/") for name in entries] == [
        b"kernel", b"kernel/firmware", b"kernel/firmware/acpi", path]
    table = subprocess.check_output(["bsdtar", "-xOf", "-", path], input=prefix)
    baseline = stock_table.read_bytes()
    assert sha256(baseline).hexdigest() == "ace26b8f01388275d6e18994e6291db22d5b2781037023a4d5cf92ee29524b41"
    assert table[:9] == baseline[:9] and table[10:24] == baseline[10:24]
    assert len(table) == len(baseline) and sum(table) % 256 == 0
    assert int.from_bytes(table[24:28], "little") == 0x3001
    assert table[28:36] == baseline[28:36]
    with tempfile.TemporaryDirectory() as tmp:
        before = disassemble(baseline, "original", Path(tmp), iasl)
        after = disassemble(table, "patched", Path(tmp), iasl)
    block = "If((PDRD()==Zero)){If((VDDE==One)){VDDE=ZeroSleep(0x01F4)}}"
    assert before.count(block) == 2
    expected = before.replace(block, "Noop" * 27).replace("0x00003000)", "0x00003001)", 1)
    assert after == expected, "The disassembled ACPI code differs outside the two reviewed blocks"
    return sha256(table).hexdigest()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run verification with Python assertions enabled.")
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("ssdt", "stock_uki", "test_uki"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--iasl", default="iasl")
    args = parser.parse_args()
    digest = verify(args.ssdt, args.stock_uki, args.test_uki, args.iasl)
    print(f"Verified UKI sections, initramfs prefix and both AML methods. Patched SSDT SHA-256: {digest}")
