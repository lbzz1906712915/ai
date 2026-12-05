import zipfile, shutil, pathlib, os, sys

SRC = pathlib.Path('/Users/mac/AI/.tmp/hg/tab_phx.apk')
OUT = pathlib.Path('/Users/mac/AI/.tmp/hg/tab_phx_noupdate.apk')
MANIFEST = pathlib.Path('/Users/mac/AI/.tmp/hg/AndroidManifest.patched.xml').read_bytes()

z = zipfile.ZipFile(SRC)
names = z.namelist()
with zipfile.ZipFile(OUT, 'w', zipfile.ZIP_DEFLATED, allowZip64=True) as out:
    for i, n in enumerate(names):
        info = z.getinfo(n)
        if n == 'AndroidManifest.xml':
            zi = zipfile.ZipInfo(n, date_time=info.date_time)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = info.external_attr
            out.writestr(zi, MANIFEST)
            continue
        zi = zipfile.ZipInfo(n, date_time=info.date_time)
        zi.compress_type = info.compress_type
        zi.external_attr = info.external_attr
        if info.compress_type == 0:
            out.writestr(zi, z.read(n))
        else:
            out.writestr(zi, z.read(n))
        if i % 4000 == 0:
            print('...', i, flush=True)
print('written', OUT, OUT.stat().st_size)
