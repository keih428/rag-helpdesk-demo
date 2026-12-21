---
id: memory-and-ssd-upgrade-guide
title: Memory and SSD Upgrade Guide
url: https://help.lumenford.example/articles/memory-and-ssd-upgrade-guide
category: Compatibility
updated: 2026-11-18
---
# Memory and SSD Upgrade Guide

Adding memory or a faster SSD is one of the easiest ways to extend the life of a computer, as long as you buy parts that actually fit. This guide explains the terms you will see on memory and SSD product pages and how to pick compatible upgrades, including for Arcwell laptops.

## Memory (RAM) basics

### SO-DIMM vs DIMM

Laptops use SO-DIMM memory modules, while desktops use full-size DIMM modules. SO-DIMM and DIMM modules are not interchangeable; a desktop DIMM will not fit in a laptop slot, and a laptop SO-DIMM will not fit in a desktop slot.

### DDR4 vs DDR5

DDR4 and DDR5 memory are not interchangeable. The two generations have different keying, meaning the notch in the module is in a different place, so a DDR5 module physically cannot be inserted into a DDR4 slot and the reverse is also true.

### Soldered memory

Some thin laptops have memory soldered directly to the motherboard. Soldered memory cannot be removed or upgraded, so choose the memory size you need at purchase.

## SSD basics

### M.2 sizes: 2242 vs 2280

The four-digit number on an M.2 SSD describes its size. The first two digits are the width and the last two are the length, in millimeters. An M.2 2242 drive is 22 mm wide and 42 mm long; an M.2 2280 drive is 22 mm wide and 80 mm long. A 2280 drive will not fit in a 2242 slot because it is too long.

### NVMe vs SATA

M.2 drives come in two types: NVMe and SATA. SATA M.2 drives do not work in NVMe-only slots, even though the connector looks similar. Every Arcwell laptop listed below uses NVMe.

### PCIe generations

NVMe drives are rated by PCIe generation. A PCIe 4.0 NVMe drive works in a PCIe 3.0 slot, but it runs at PCIe 3.0 speeds. In the same way, newer slots generally accept older drives; the Arcwell Pro 16's PCIe 5.0 slot is backward compatible with PCIe 4.0 drives.

| Drive | PCIe 3.0 slot | PCIe 4.0 slot | PCIe 5.0 slot |
|---|---|---|---|
| PCIe 3.0 NVMe | Works at 3.0 speed | Works at 3.0 speed | Works at 3.0 speed |
| PCIe 4.0 NVMe | Works at 3.0 speed | Works at 4.0 speed | Works at 4.0 speed |
| SATA M.2 | Not in NVMe-only slots | Not in NVMe-only slots | Not in NVMe-only slots |

## Arcwell upgrade options

| Model | Can you add RAM? | RAM type and maximum | SSD slot |
|---|---|---|---|
| Arcwell Air 13 (2025) | No, 16 GB soldered | LPDDR5 | 1 × M.2 2242 NVMe PCIe 4.0 |
| Arcwell Air 15 (2025) | No, soldered | LPDDR5 | 1 × M.2 2280 NVMe PCIe 4.0 |
| Arcwell Pro 14 (2024) | Yes, 2 SO-DIMM slots | DDR5-5600, max 64 GB | 2 × M.2 2280 NVMe PCIe 4.0 |
| Arcwell Pro 16 (2025) | Yes, 2 SO-DIMM slots | DDR5-5600, max 96 GB | 1 × M.2 2280 PCIe 5.0 |
| Arcwell Studio 15 (2023) | Yes, 1 slot | 8 GB soldered + DDR4-3200 SO-DIMM, max 40 GB | 1 × M.2 2280 NVMe PCIe 3.0 |

- The Arcwell Air 13 and Air 15 have soldered memory, so their RAM cannot be upgraded.
- The Arcwell Pro 14 accepts DDR5-5600 SO-DIMM memory, up to 64 GB across two slots.
- The Arcwell Pro 16 accepts DDR5-5600 SO-DIMM memory, up to 96 GB across two slots.
- The Arcwell Studio 15 uses DDR4-3200 SO-DIMM memory in its single slot, with a total maximum of 40 GB including the 8 GB soldered on board. DDR5 modules will not fit the Studio 15.
- The Arcwell Air 13 needs a short M.2 2242 SSD; every other Arcwell model uses M.2 2280.
- The Arcwell Pro 14 has two M.2 2280 slots, so you can keep the original drive and add a second one.

More details on each model, including charging, are in [Arcwell laptop compatibility](arcwell-laptop-compatibility).

## Before you upgrade

1. Back up your data, especially before replacing an SSD.
2. Shut the laptop down fully and unplug the charger.
3. Touch a grounded metal object to discharge static electricity before handling parts.
4. After installing a new SSD, reinstall or restore your operating system.

## Warranty and returns

Opening a laptop to add memory or storage is generally allowed by the manufacturer on models with upgrade slots, but damage caused during an upgrade may not be covered. Lumenford Care does not cover damage from unauthorized repair or modification. Check the manufacturer's terms in [Manufacturer warranty](manufacturer-warranty) and the coverage limits in [Lumenford Care plans](lumenford-care-plans).

Laptops and desktops have a 15-day return window, and opened, non-defective laptops have a 10% restocking fee. See [Restocking fees](restocking-fees).

## Related articles

- [Arcwell laptop compatibility](arcwell-laptop-compatibility)
- [Return windows by category](return-windows-by-category)
- [Contact support](contact-support)
