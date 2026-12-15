$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    New-Item -Path build -ItemType Directory -Force | Out-Null
    foreach ($target in @('ram','flash')) {
        $base = if ($target -eq 'flash') { '0x08000000' } else { '0x20000000' }
        $out = "build/KB84_$target"
        $files = @('main.c','clock.c','usb.c','keys.c','scan.c','config.c','store.c','lights.c')
        arm-none-eabi-gcc -mcpu=cortex-m4 -mthumb -Os -std=gnu11 -g -ffreestanding -fno-builtin -nostdlib -Wall -Wextra -Werror "-Wl,--defsym=IMAGE_BASE=$base" "-Wl,-Map=$out.map" -T kb.ld @files -lgcc -o "$out.elf"
        if ($LASTEXITCODE) { throw "Build failed for $target" }
        arm-none-eabi-objcopy -O binary "$out.elf" "$out.bin"
        if ($LASTEXITCODE) { throw "Image conversion failed for $target" }
        if ($target -eq 'flash') {
            arm-none-eabi-objcopy -O ihex "$out.elf" "$out.hex"
            if ($LASTEXITCODE) { throw "HEX conversion failed" }
            if ((Get-Item -LiteralPath "$out.bin").Length -gt 8192) { Write-Warning 'Exceeds the 8 KiB single-page limit of probe.py.' }
        }
        arm-none-eabi-size "$out.elf"
        if ($LASTEXITCODE) { throw "Size check failed" }
    }
} finally { Pop-Location }
