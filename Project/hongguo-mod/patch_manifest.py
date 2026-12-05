import zipfile, struct, pathlib

SRC = '/Users/mac/AI/.tmp/hg/tab_phx.apk'

def parse_pool(d, base):
    typ, hsz, size = struct.unpack_from('<HHI', d, base)
    cnt, scnt, flags, sstart, sstyle = struct.unpack_from('<IIIII', d, base + 8)
    offs = struct.unpack_from('<%dI' % cnt, d, base + hsz)
    utf8 = bool(flags & (1 << 8))
    out = []
    for o in offs:
        p = base + sstart + o
        if utf8:
            n = d[p]; p += 1
            if n & 0x80: p += 1
            ln = d[p]; p += 1
            if ln & 0x80:
                ln = ((ln & 0x7f) << 8) | d[p]; p += 1
            out.append(d[p:p + ln].decode('utf-8', 'replace'))
        else:
            n = struct.unpack_from('<H', d, p)[0]; p += 2
            if n & 0x8000:
                n = ((n & 0x7fff) << 16) | struct.unpack_from('<H', d, p)[0]; p += 2
            out.append(d[p:p + n * 2].decode('utf-16-le', 'replace'))
    return out

m = bytearray(zipfile.ZipFile(SRC).read('AndroidManifest.xml'))
strings = parse_pool(m, 8)

pos = 8
targets = []
while pos < len(m):
    typ, hsz, size = struct.unpack_from('<HHI', m, pos)
    if typ == 0x0102:
        ns, name, astart, asize, acount = struct.unpack_from('<IIHHH', m, pos + 16)
        if strings[name] == 'provider':
            hit = {}
            for k in range(acount):
                ap = pos + 16 + astart + k * asize
                ans, aname, araw, vsize, res0, vtype, vdata = struct.unpack_from('<IIIHBBI', m, ap)
                hit[strings[aname]] = (ap, vtype, vdata, araw)
            nm = hit.get('name')
            if nm and nm[3] < len(strings) and 'Cookiee' in strings[nm[3]]:
                targets.append((pos, hit))
    pos += size

print('targets', len(targets))
for pos0, hit in targets:
    print('provider at', pos0, 'name', strings[hit['name'][3]])
    ap, vtype, vdata, araw = hit['enabled']
    print('  enabled attr ap=%d vtype=%#x vdata=%#x' % (ap, vtype, vdata))
    # vtype at ap+15, vdata at ap+16
    print('  bytes:', m[ap:ap + 20].hex())
    # 改成 false
    struct.pack_into('<I', m, ap + 16, 0)
    struct.pack_into('<B', m, ap + 15, 0x12)
    print('  patched:', m[ap:ap + 20].hex())

pathlib.Path('/Users/mac/AI/.tmp/hg/AndroidManifest.patched.xml').write_bytes(bytes(m))
print('manifest patched len', len(m))
