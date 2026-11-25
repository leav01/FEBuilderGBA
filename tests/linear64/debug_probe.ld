ENTRY(start)
SECTIONS {
    .boot 0x080000c0 : { *(.boot) }
    .higharm 0x0a001000 : { *(.higharm) }
    .highthumb 0x0a001040 : { *(.highthumb) }
}
