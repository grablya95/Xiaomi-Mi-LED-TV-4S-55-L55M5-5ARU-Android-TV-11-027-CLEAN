"""Generate the exact intermediate MediaTek DEX for PatchInput.java.
Input is the system app from 026, output is input.dex, not a signed APK.
"""
import argparse,hashlib,struct,zlib,zipfile
from pathlib import Path

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('original_apk',type=Path)
    args=a.parse_args()
    with zipfile.ZipFile(args.original_apk) as z:
        data=bytearray(z.read('classes.dex'))
    if hashlib.sha256(data).hexdigest()!='d0aaa661b2f63c04ea12c751de77707decd640994c24153c81399e01cae26ace':
        raise SystemExit('Only the unmodified DEX from Nino 026 is supported.')
    # When the requested path equals InputInvalid, choose TvInputConst.InputMain.
    # The next instruction begins at the same address as in the original.
    data[1159366:1159390]=bytes.fromhex('600012070107290009000000000000000000000000000000')
    data[12:32]=hashlib.sha1(data[32:]).digest()
    struct.pack_into('<I',data,8,zlib.adler32(data[12:]))
    if hashlib.sha256(data).hexdigest()!='3fed8c1b6f8e695d1968625808d0862a16817a5d5472e1740151300c76c88adc':
        raise SystemExit('Intermediate DEX differs from the reference.')
    with Path('input.dex').open('xb') as f:
        f.write(data)
if __name__=='__main__':
    main()
