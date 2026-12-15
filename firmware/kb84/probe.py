"""Read KB84 diagnostics, or flash a locally built KB84 image on a known board."""
import argparse
import hashlib
import json
import shutil
import struct
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FLASH = 0x08000000
PAGE = 8192
FLM = Path('Devices/Nationstech/N32H47x_512.FLM')
ALGO_HASH = 'c6a0e22e1a8d8f3c9448e9eec0deace027cb4e9f94ec7e9dece422c3d11306c9'

def check(ok, what):
    if not ok:
        raise RuntimeError(what)

def digest(data):
    return hashlib.sha256(data).hexdigest()

def program(p, image, expected, backup):
    data = image.read_bytes()
    sp, entry = struct.unpack_from('<II',data)
    check(sp==0x20010000 and FLASH<entry<FLASH+len(data) and entry&1 and
          len(data)%8==0 and len(data)<=PAGE, "Image is not a supported KB84 flash binary")
    def read():
        p.exec_command('InvalidateCache')
        return struct.pack('<2048I',*p.memory_read32(FLASH,2048))
    p.reset(halt=True)
    try:
        check(p.halted() and (p.memory_read32(0x40022018,1)[0]&3)==0,
              "Check target reset and protection")
        old = read()
        check(read()==old, "Unstable readback")
        backup.mkdir(exist_ok=True, parents=True)
        dest = backup/(digest(old)+'.bin')
        if not dest.exists():
            dest.write_bytes(old)
        check(dest.read_bytes()==old, "Page backup mismatch")
        print("Current page SHA256",digest(old))
        if old==data.ljust(PAGE,b'\xff'):
            print('Image already installed')
            return
        check(old==b'\xff'*PAGE or expected==digest(old),
              'Nonblank page. Verify the displayed SHA256 and pass --replace-page SHA256 to replace it')
        p.flash(data, FLASH)
        p.reset(halt=True)
        check(read()==data.ljust(PAGE,b'\xff'), "Firmware verify failed")
        print('Flash verified',len(data),digest(data))
    finally:
        p.reset(halt=False)

def status(p):
    p.exec_command('InvalidateCache')
    names = ('magic stage ms ticks clock_error resets setup setup0 setup1 config suspend '
             'tx rx feature frames dma_error storage cfg_error key_count key_events sof_ms '
             'stalls active state report_count err_usb generation').split()
    out = dict(zip(names,p.memory_read32(0x20010000,len(names))))
    out['vtref_mV']=p.hardware_status.VTarget
    out['halted']=p.halted()
    out['fault']=hex(p.memory_read32(0xe000ed28,1)[0])
    for name in ('magic','setup0','setup1','storage'):
        out[name]=hex(out[name])
    for name,addr in [('usb_fn',0x4000484c),('usb_addr',0x40004850),('usb_ep0',0x40004800)]:
        out[name]=hex(p.memory_read32(addr,1)[0])
    return out

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--dll',type=Path,default=Path('C:/Program Files/SEGGER/JLink/JLink_x64.dll'))
    parser.add_argument('--support',type=Path,default=ROOT.parent/'tools'/'jlink')
    parser.add_argument('--serial',type=int)
    parser.add_argument('--matrix-test',type=int,default=0,metavar='SECONDS',
                        help='Count distinct physical positions while you manually test switches, no key history')
    parser.add_argument('--flash',action='store_true',help='Program build/KB84_flash.bin, reset and verify')
    parser.add_argument('--replace-page',help='Expected SHA256 of the full old 8 KiB application page')
    parser.add_argument('--release',action='store_true',help='Use the supplied, hash-checked RevC binary with --flash')
    args=parser.parse_args()
    check(not args.release or args.flash, "--release requires --flash")
    check(not args.replace_page or args.flash, "--replace-page requires --flash")
    image=ROOT.parent/'prebuilt'/'KB84_flash.bin' if args.release else ROOT/'build'/'KB84_flash.bin'
    if args.flash:
        check(image.is_file(), "Image missing. Run build.ps1 or select --release")
        if args.release:
            check(digest(image.read_bytes()) == "0aa471047550e15664393ecfd2db80d879eb38784388101ee16740c97983bbb3", "Unexpected release firmware")
    check((args.support/FLM).is_file(), "Missing FLM. Run python tools/prepare_jlink.py --download from package root")
    check(args.dll.is_file(), "J-Link x64 DLL not found. Set --dll to the installed JLink_x64.dll")
    import pylink
    check(0<=args.matrix_test<=600,"Use a test duration from 0 to 600 seconds")
    check(not args.flash or args.serial, "Specify the probe serial for programming")
    check(digest((args.support/FLM).read_bytes())==ALGO_HASH, "Unexpected N32 Flash algorithm")
    # Isolate the one-device database from installed J-Link software.
    path=Path(tempfile.gettempdir())/'KB84_N32H473CE_Driver'/digest(args.dll.read_bytes())[:16]
    (path/FLM.parent).mkdir(parents=True,exist_ok=True)
    for src,dst in ((args.dll,path/'JLink_x64.dll'),(args.support/FLM,path/FLM),
                    (args.support/'JLinkDevices.xml',path/'JLinkDevices.xml')):
        if not dst.exists() or dst.read_bytes()!=src.read_bytes():
            shutil.copyfile(src,dst)
    lib=pylink.library.Library(dllpath=str(path/'JLink_x64.dll'),use_tmpcpy=False)
    p=pylink.JLink(lib=lib)
    p.exec_command('SuppressGUI = 1')
    p.exec_command('DisableAutoUpdateFW')
    choices=[e.SerialNumber for e in p.connected_emulators(host=pylink.enums.JLinkHost.USB)
             if args.serial is None or e.SerialNumber==args.serial]
    check(len(choices)==1,"Select one connected USB J-Link using --serial")
    check(p._dll.JLINKARM_DEVICE_GetIndex(b'N32H473CE')>=0,"Device database unavailable")
    try:
        p.open(serial_no=choices[0])
        check(3050<=p.hardware_status.VTarget<=3500,"Unexpected target voltage")
        p.set_tif(pylink.enums.JLinkInterfaces.SWD)
        p.connect('N32H473CE',speed=1000)
        check(p.memory_read32(0xe000ed00,1)[0]==0x410fc241,"Unexpected CPU ID")
        if args.flash:
            program(p,image,args.replace_page,ROOT/'backups')
            time.sleep(1.8)
        s=status(p)
        print(json.dumps(s,indent=2))
        if args.matrix_test:
            check(s['magic']=='0x4b423834' and s['stage']==4 and not s['halted'], "Application not running")
            print('Press each switch briefly. If USB is configured, keys will also reach the host.')
            seen=set()
            start=time.monotonic()
            while time.monotonic()-start<args.matrix_test and len(seen)<84:
                p.exec_command('InvalidateCache')
                data=p.memory_read8(0x20010000+108,84)
                check(all(x in (0,1) for x in data),"Unexpected raw key data")
                seen.update(i+1 for i,v in enumerate(data) if v)
                time.sleep(.03)
            print('Observed positions:', len(seen), '/84')
            print('Unseen positions:', ' '.join('SW%d'%i for i in range(1,85) if i not in seen))
    finally:
        p.close()

if __name__=='__main__':
    main()
