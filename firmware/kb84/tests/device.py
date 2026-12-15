"""KB84 hardware check with hidapi. Read-only unless --exercise is specified."""
import argparse
import hashlib
import json
import time
from pathlib import Path
import hid

def check(condition, message):
    if not condition:
        raise RuntimeError(message)

class Keyboard:
    def __init__(self):
        devs = [d for d in hid.enumerate(0x1209, 1)
                if d["product_string"] == "KB84 N32 Keyboard" and
                d["usage_page"] == 0xff60 and d["usage"] == 0x61]
        check(len(devs) == 1, "Expected exactly one KB84 vendor HID interface")
        self.dev = hid.device()
        self.dev.open_path(devs[0]["path"])
        self.seq = 0
        info = self.cmd(1)
        check(len(info) >= 15 and info[:2] == b'\x2c\x03', "Unexpected protocol")
    def cmd(self, op, offset=0, n=0, data=b'', expected=0):
        self.seq = (self.seq + 1) & 255
        frame = bytes((0x84,1,op,self.seq,offset & 255,offset >> 8,n,0)) + data
        check(len(frame) <= 64, "Frame too large")
        sent = self.dev.send_feature_report(b'\0' + frame.ljust(64,b'\0'))
        check(sent == 65, f"Feature send failed, command {op}, offset {offset}, result {sent}")
        if op == 5:
            time.sleep(.10)
        result = bytes(self.dev.get_feature_report(0,65))
        if len(result)==65 and result[0]==0:
            result=result[1:]
        check(len(result)==64 and result[:6]==frame[:6] and result[7]==expected,
              f"Unexpected reply to {op} at {offset}: {result.hex()}")
        return result[8:8+result[6]]
    def read(self):
        cfg = b''.join(self.cmd(2,i,min(56,812-i)) for i in range(0,812,56))
        check(len(cfg)==812, "Incomplete read")
        return cfg
    def apply(self, cfg):
        check(len(cfg)==812, "Config size")
        self.cmd(7)
        for i in range(0,812,56):
            b=cfg[i:i+56]
            self.cmd(3,i,len(b),b)
        self.cmd(4)
        check(self.read()==cfg, "Apply readback mismatch")
    def close(self):
        self.dev.close()

def test(exercise=False):
    k=Keyboard()
    try:
        old=k.read()
        info=k.cmd(1)
        out={'sha256':hashlib.sha256(old).hexdigest(),'length':len(old),
             'mode':old[552],'brightness':old[553],'speed':old[554],
             'stored':bool(info[2]&1),'locks':info[3],
             'pressed':[i+1 for i in range(84) if info[4+i//8]&(1<<(i%8))]}
        if not exercise:
            return out
        check(not out['pressed'], "Release all switches before test")
        k.cmd(2,811,2,expected=1)
        k.cmd(7); k.cmd(3,552,1,b'\xff'); k.cmd(4,expected=3)
        check(k.read()==old,"Invalid config changed live bindings")
        try:
            candidate=bytearray(old)
            candidate[85]=192  # Fn + F1 bound to macro slot 1, never executed by test
            candidate[168:174]=bytes((0,108,4,0,0,0))
            candidate[552:558]=bytes((5,30,5,25,180,255))
            candidate[558:810]=bytes(252)
            candidate[558:561]=bytes((0,100,0))
            candidate[807:810]=bytes((0,0,100))
            k.apply(candidate)
            time.sleep(.35)
            out['temporary_edit_verified']=True
        finally:
            k.apply(old)
        out['restored']=k.read()==old
        return out
    finally:
        k.close()

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument('--exercise',action='store_true',help='Test temporary mapping and lights then restore. Does not save to flash.')
    ap.add_argument('--out',type=Path)
    options=ap.parse_args()
    result=json.dumps(test(options.exercise),indent=2)
    if options.out:
        options.out.write_text(result+'\n',encoding='utf8')
    print(result)
