$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    foreach ($target in @('ram', 'flash')) {
        $base = if ($target -eq 'ram') { '0x20000000' } else { '0x08000000' }
        $name = "KB84_LED1_$target"
        arm-none-eabi-gcc -mcpu=cortex-m4 -mthumb -Os -std=gnu11 -ffreestanding -fno-builtin -nostdlib -Wall -Wextra -Werror "-Wl,--defsym=IMAGE_BASE=$base" -T led1.ld led1.c -o "$name.elf"
        if ($LASTEXITCODE) { throw "Build failed for $target" }
        arm-none-eabi-objcopy -O binary "$name.elf" "$name.bin"
        if ($LASTEXITCODE) { throw "Image conversion failed for $target" }
        arm-none-eabi-size "$name.elf"
    }
} finally {
    Pop-Location
}
