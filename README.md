# Fujitsu LIFEBOOK WU2/G resume experiment

This repository contains scripts to build and verify a separate Linux boot image for a Fujitsu LIFEBOOK WU2/G whose internal screen stayed black after waking from suspend. The patch overrides one ACPI table during Linux boot. The BIOS stays at version 1.61. [Related Fujitsu investigation](https://bbs.archlinux.org/viewtopic.php?pid=2263544#p2263544)

## What worked on the test laptop

On one FMVWGU28 (board FJNB2E0 C1), four earlier resumes across two kernel versions logged an Intel i915 link-training error on the internal eDP panel. With the patch active on Omarchy kernel 7.3.6-11, the laptop completed three consecutive s2idle suspend/wake cycles without that error. The tester confirmed a usable desktop on the internal panel after the first two cycles. The display outcome for the third cycle is unconfirmed.

The builder checks the exact original ACPI table and boot image by SHA-256. Even another WU2/G can have a different boot image. If either input differs, the builder stops. The result above covers one laptop and kernel configuration.

## What changes

The original IgfxSsdt table can clear the panel VDD bit and wait 500 ms inside two graphics methods, `_DOD` and `GLID`. The test table replaces just those guarded blocks with equal-length AML Noops. It retains the surrounding display enumeration and lid notifications, increments the OEM revision from 0x3000 to 0x3001 and recalculates the checksum. The table is loaded from an uncompressed initramfs prefix. The change lasts for the selected boot. [Kernel ACPI override documentation](https://docs.kernel.org/admin-guide/acpi/initrd_table_override.html)

## Build and verify

This build targets the exact SSDT and unsigned Omarchy 7.3.6-11 boot image reviewed on this machine. Both inputs are SHA-256 pinned. A firmware or kernel update requires a fresh review. Keep all machine-specific inputs and outputs in the private local `build/` directory. Requirements are Python 3.11+, GNU binutils, GNU cpio, bsdtar and Intel iASL (Arch package `acpica`).

```sh
umask 077
mkdir -p build
sudo cat /sys/firmware/acpi/tables/SSDT4 > build/original.aml
sudo cat /boot/EFI/Linux/omarchy_linux-omarchy.efi > build/original.efi
python build.py build/original.aml build/original.efi build/wu2g-resume-test.efi
python verify.py build/original.aml build/original.efi build/wu2g-resume-test.efi
```

The verifier checks every UKI section's contents and address, the original initramfs as an exact suffix, the contents of the prepended archive, the ACPI checksum and a comparison of the entire disassembled table. The matching stock and patched SSDT digests are respectively `ace26b8f01388275d6e18994e6291db22d5b2781037023a4d5cf92ee29524b41` and `1c74feeec92a82c6f7682e4c4126fff01758bdc61d22e20b6aaa9890baaa2253`. [Linux initramfs format](https://www.kernel.org/doc/html/latest/driver-api/early-userspace/buffer-format.html)

## Separate Limine entry

The build only writes the specified local output. To deploy it on the reviewed installation, place that verified image at `/boot/EFI/wu2g-test/resume.efi`. Back up the current `/boot/limine.conf`. Append the stanza below after its final entry, replacing `DIGEST` with the 128 hexadecimal digits from `b2sum` of the installed image. Preserve the existing default, entries and boot arguments. The reviewed stock entry's command line matches the one embedded in the UKI.

```text
/WU2G resume test
  protocol: efi
  path: boot():/EFI/wu2g-test/resume.efi#DIGEST
```

## Manual test on this laptop

1. Save open work. Select **WU2G resume test** in Limine for one boot. The entry points to a separate image under `/EFI/wu2g-test/`. This machine uses an unsigned stock image with Secure Boot disabled.
2. Before suspending, check which table Linux loaded. The active IgfxSsdt must have the patched SHA-256 above. On a stock boot the expected value is the original digest.

   ```sh
   sudo sha256sum /sys/firmware/acpi/tables/SSDT* | grep -E '^(ace26b8f01388275|1c74feeec92a82c6)'
   cat /sys/power/mem_sleep
   ```

3. With `[s2idle]` selected, suspend once and wake the laptop. Check for a usable internal display and collect the current boot's journal. Repeat twice only after a successful first cycle.

   ```sh
   journalctl -k -b -g 'PM: suspend (entry|exit)|Failed to enable link training|ACPI: Table Upgrade'
   ```

4. For the stock configuration select **Omarchy → linux-omarchy**. If the display stays black, recover the machine and use the stock entry on the next boot. A hard power-off can lose unsaved work. After recovery use `journalctl -k -b -1` for the failed boot.

To remove the optional entry, delete only the final `/WU2G resume test` stanza from the live Limine configuration and the test image in `/EFI/wu2g-test/` on the ESP. Keep later kernel or snapshot entries if the boot manager has since updated its configuration.
