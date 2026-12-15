"""Compile and execute host-only matrix and HID logic tests. No connected device needed."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

src = Path(__file__).with_suffix('.c').resolve()

with tempfile.TemporaryDirectory(prefix='kb84-test-') as directory:
    windows = os.name == 'nt'
    lib = Path(directory) / ('kb84.dll' if windows else 'kb84.so')
    cc = os.environ.get('HOST_CC', 'clang' if windows else 'cc')
    args = [cc, '-ffreestanding', '-fno-builtin', '-fno-stack-protector', '-nostdlib',
            '-std=gnu11', '-Os', '-Wall', '-Wextra', '-Werror', '-shared']
    if windows:
        args += ['-fuse-ld=lld', '-Wl,/noentry,/nodefaultlib,/noimplib']
    else:
        args += ['-fPIC']
    subprocess.run([*args, str(src), '-o', str(lib)], cwd=directory, check=True)
    # Run in a child so the Windows loader closes the DLL before directory cleanup.
    result = subprocess.check_output([sys.executable, '-c',
        'import ctypes,sys; print(ctypes.CDLL(sys.argv[1]).kb84_test())', str(lib)])
    if int(result):
        raise SystemExit(f'Failed check at {src}:{int(result)}')
    print('PASS: USB descriptors, requests, feature reports, LED state, suspend and reset (register model).')

