"""Kemper floorboard-link scrambler: 32-bit Galois LFSR, mask 0xD0000001, one clock per payload byte.
Seed = the 4 payload bytes of the sender's own type-0x28 frame (big-endian)."""
MASK=0xD0000001
class Scrambler:
    def __init__(self, seed4):
        self.s=int.from_bytes(seed4,'big')
    def next(self):
        k=self.s&0xff
        self.s=(self.s>>1)^(MASK if self.s&1 else 0)
        return k
    def xor(self,data):
        return bytes(b^self.next() for b in data)
