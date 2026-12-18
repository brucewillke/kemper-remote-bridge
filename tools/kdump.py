"""Decode a relay log to plaintext frames. usage: kdump.py LOG [--all]"""
import sys,os
here=os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0,here); sys.path.insert(0,os.path.dirname(here))  # kscr.py lives one level up
from decode import frames
from kscr import Scrambler
def plain(path):
    sc={}
    for t,d,ty,p in frames(path):
        if p is None:
            if d=='accept': sc={}
            yield t,d,None,None; continue
        if ty=='txt': yield t,d,'txt',p; continue
        if d not in sc:
            if ty==0x28: sc[d]=Scrambler(p)
            yield t,d,ty,p; continue
        yield t,d,ty,sc[d].xor(p)
if __name__=='__main__':
    for t,d,ty,p in plain(sys.argv[1]):
        if p is None: print('%8.2f ---- %s'%(t,d)); continue
        if ty=='txt': print('%8.2f %s txt %r'%(t,d,p)); continue
        if ty==6 and '--all' not in sys.argv: continue
        print('%8.2f %s %02x [%2d] %s | %s'%(t,d,ty,len(p),p.hex(' '),''.join(chr(c) if 32<=c<127 else '.' for c in p)))
