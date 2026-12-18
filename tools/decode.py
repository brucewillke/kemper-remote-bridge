import json,sys,collections
def frames(path):
    bufs={'R>P':b'','P>R':b''}
    for l in open(path):
        r=json.loads(l)
        if r['kind']!='data': 
            if r['kind'] in('accept','close','error'): bufs={'R>P':b'','P>R':b''}; yield r['t'],r['kind'],None,None
            continue
        b=bufs[r['dir']]+bytes.fromhex(r['hex'])
        while b:
            if b[0]!=0xaa:
                i=b.find(b'\n')
                if i<0: break
                yield r['t'],r['dir'],'txt',b[:i+1]; b=b[i+1:]; continue
            if len(b)<2 or len(b)<2+b[1]: break
            L=b[1]; yield r['t'],r['dir'],b[2],b[3:2+L]; b=b[2+L:]
        bufs[r['dir']]=b
if __name__=='__main__':
    path=sys.argv[1]; since=float(sys.argv[2]) if len(sys.argv)>2 else 0
    cnt=collections.Counter(); lens=collections.defaultdict(collections.Counter)
    for t,d,ty,p in frames(path):
        if p is None: print('%8.2f -- %s'%(t,d)); continue
        if ty=='txt': print('%8.2f %s txt %r'%(t,d,p[:60])); continue
        cnt[(d,ty)]+=1; lens[(d,ty)][len(p)]+=1
        if t>=since and ty!=6 and '-q' not in sys.argv: print('%8.2f %s %02x [%2d] %s'%(t,d,ty,len(p),p[:40].hex(' ')))
    print('--- counts (dir,type): n {payload_len: n}')
    for k in sorted(cnt): print(k[0],'%02x'%k[1],cnt[k],dict(lens[k]))
