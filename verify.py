"""Check either the downloaded BIN or the exact copy on FAT32. No writes."""
import argparse
import hashlib
from pathlib import Path
import struct
import zlib

SHA256="6d7a493cb7c4eef559b8abdba839cc97bdea1a86d2a7ca8b5c28992d77d1462f"
SIZE=880971808

def check(path):
    if not path.is_file() or path.stat().st_size!=SIZE:
        raise SystemExit("Wrong file or size. Do not flash.")
    with path.open('rb') as f:
        header=f.read(16384)
        h=hashlib.sha256(header)
        crc=0
        remaining=SIZE-16384-32
        while remaining>0:
            block=f.read(min(1048576,remaining))
            if not block:
                raise SystemExit("Input truncated. Do not flash.")
            h.update(block)
            crc=zlib.crc32(block,crc)
            remaining-=len(block)
        end=f.read(32)
        h.update(end)
        if h.hexdigest()!=SHA256 or f.read(1):
            raise SystemExit("Unexpected SHA-256. Do not flash.")
        expected=b'12345678'+struct.pack('<II',zlib.crc32(header),crc)+header[:16]
        if end!=expected:
            raise SystemExit("Invalid MStar CRC. Do not flash.")
    print("OK | Xiaomi Mi LED TV 4S 55 (L55M5-5ARU) | Android TV 11 | 027 CLEAN | nino m7322 | PI.5925")
    print("SHA-256",SHA256)
    print("WARNING: erases userdata and cache. File verified only. Check hardware separately.")

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image',type=Path)
    check(parser.parse_args().image)
