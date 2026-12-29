"""Minimal nino USB containers with independent CRC and decompression checks.

Builds files only. Never connects to or flashes a device. The probe has no
storage-writing command. Firmware containers replace system/vbmeta and can
explicitly clear userdata/cache; no other partition or verification setting is
changed. Hardware acceptance and successful boot require separate tests.
"""
import argparse,hashlib,json,pathlib,re,struct,subprocess,zlib

HEADER=16384;ALIGN=4096;CHUNK=64*1024*1024
MAGIC=b'12345678';RAM='0x50000000'
PREFIX='# MSTAR FIRMWARE. Nino USB tools\n# L55M5-5ARU / nino / m7322 only\n'

def sha(path):
 with pathlib.Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def make(out,kind,system=None,vbmeta=None,lzop=None,wipe=False):
 out=pathlib.Path(out)
 if out.exists():raise FileExistsError(out)
 manifest={'device':'nino','label_model':'L55M5-5ARU','kind':kind,
   'hardware_tested':False,'changes_verification_settings':False,'segments':[],
   'write_partitions':[] if kind=='probe' else ['system','vbmeta'],
   'erase_partitions':([] if kind=='probe' else ['system','vbmeta'])+(['userdata','cache'] if wipe else [])}
 lines=[PREFIX.rstrip()]
 if kind=='android11' and wipe:lines.append('# Nino Android 11 build 027 CLEAN / PI.5925 vendor only');crc=0
 with out.open('w+b') as f:
  f.write(b'\xff'*HEADER)
  def add(data,partition,encoding,unpacked_size):
   nonlocal crc
   offset=f.tell();padding=(-len(data))%ALIGN
   f.write(data);f.write(b'\xff'*padding)
   crc=zlib.crc32(data,crc);crc=zlib.crc32(b'\xff'*padding,crc)
   rec={'offset':offset,'size':len(data),'partition':partition,
        'encoding':encoding,'unpacked_size':unpacked_size}
   manifest['segments'].append(rec)
   lines.append(f'filepartload {RAM} $(UpgradeImage) {offset:#x} {len(data):#x}')
  if kind=='probe':
   data=b'NINO_USB_CONTAINER_TEST_NO_FLASH\n'.ljust(4096,b'\0')
   add(data,None,'raw',len(data))
   lines.append('echo NINO_USB_CONTAINER_TEST_NO_FLASH')
  else:
   system=pathlib.Path(system);vbmeta=pathlib.Path(vbmeta)
   if system.stat().st_size!=1572864000 or vbmeta.stat().st_size!=8192:raise ValueError('Unexpected nino image size')
   b=vbmeta.read_bytes()
   if b[:4]!=b'AVB0' or struct.unpack_from('>I',b,120)[0]!=0:raise ValueError('AVB must remain enabled')
   manifest['system_sha256']=sha(system);manifest['vbmeta_sha256']=sha(vbmeta)
   lines.extend(['# system','mmc erase.p system'])
   chunk_file=out.with_suffix('.chunk.lzo')
   with system.open('rb') as image:
    index=0
    while data:=image.read(CHUNK):
     with chunk_file.open('wb') as compressed:
      subprocess.run([str(lzop),'-1','-c'],input=data,stdout=compressed,check=True)
     compressed=chunk_file.read_bytes()
     if not compressed.startswith(b'\x89LZO\0\r\n\x1a\n'):raise ValueError('Unexpected LZO framing')
     if len(compressed)>CHUNK+1024*1024:raise ValueError('Unexpected RAM requirement')
     add(compressed,'system','lzop',len(data))
     cmd='mmc unlzo' if index==0 else 'mmc unlzo.cont'
     lines.append(f'{cmd} {RAM} {len(compressed):#x} system')
     index+=1
     print(json.dumps({'kind':kind,'compressed_chunk':index}),flush=True)
   chunk_file.unlink()
   lines.append('# vbmeta');add(b,'vbmeta','raw',len(b))
   lines.extend(['mmc erase.p vbmeta',f'mmc write.p {RAM} vbmeta {len(b):#x}'])
   if wipe:lines.extend(['# clean install: erases ALL user accounts, apps and local files. No automatic restoration.',
                         'mmc erase.p userdata','mmc erase.p cache'])
   lines.extend(['setenv MstarUpgrade_complete 1','saveenv'])
  lines.append('% <- this is end of file symbol')
  text='\n'.join(lines)+'\n';header=text.encode('ascii')
  if len(header)>HEADER:raise ValueError('Header too large')
  header=header.ljust(HEADER,b'\xff');f.seek(0);f.write(header);f.seek(0,2)
  f.write(MAGIC+struct.pack('<II',zlib.crc32(header),crc)+header[:16])
 manifest['bytes']=out.stat().st_size;manifest['sha256']=sha(out)
 out.with_suffix('.json').write_text(json.dumps(manifest,indent=2))
 out.with_suffix('.header.txt').write_text(text)
 return manifest

def verify(out,lzop):
 out=pathlib.Path(out);m=json.loads(out.with_suffix('.json').read_text())
 if m['device']!='nino' or m['label_model']!='L55M5-5ARU':raise ValueError('Model mismatch')
 size=out.stat().st_size
 with out.open('rb') as f:
  h=f.read(HEADER);f.seek(-32,2);footer=f.read(32)
  if footer[:8]!=MAGIC or footer[16:]!=h[:16]:raise ValueError('Footer framing')
  crc1,crc2=struct.unpack('<II',footer[8:16])
  if zlib.crc32(h)!=crc1:raise ValueError('Header CRC')
  f.seek(HEADER);remaining=size-HEADER-32;crc=0
  while remaining:
   b=f.read(min(1024*1024,remaining));remaining-=len(b);crc=zlib.crc32(b,crc)
  if crc!=crc2:raise ValueError('Payload CRC')
  hashes={p:hashlib.sha256() for p in m['write_partitions']};unpacked={p:0 for p in hashes}
  for rec in m['segments']:
   f.seek(rec['offset']);b=f.read(rec['size'])
   if rec['offset']%ALIGN or len(b)!=rec['size']:raise ValueError('Segment bounds')
   p=rec['partition']
   if rec['encoding']=='lzop':
    temporary=out.with_suffix('.verify.lzo');temporary.write_bytes(b)
    proc=subprocess.Popen([str(lzop),'-d','-c',str(temporary)],stdout=subprocess.PIPE)
    count=0
    while b:=proc.stdout.read(1024*1024):hashes[p].update(b);count+=len(b)
    if proc.wait()!=0:raise ValueError('LZO decompression failed')
    temporary.unlink()
    if count!=rec['unpacked_size']:raise ValueError('Decompressed size')
    unpacked[p]+=count
   elif p:hashes[p].update(b);unpacked[p]+=len(b)
  for p in hashes:
   if hashes[p].hexdigest()!=m[p+'_sha256']:raise ValueError('Round-trip digest: '+p)
 # Restrict script commands to the deliberately small mutation surface.
 allowed=re.compile(r'^(?:filepartload 0x50000000 \$\(UpgradeImage\) 0x[0-9a-f]+ 0x[0-9a-f]+|mmc erase\.p (?:system|vbmeta|userdata|cache)|mmc unlzo(?:\.cont)? 0x50000000 0x[0-9a-f]+ system|mmc write\.p 0x50000000 vbmeta 0x2000|setenv MstarUpgrade_complete 1|saveenv|echo NINO_USB_CONTAINER_TEST_NO_FLASH)$')
 text=h.split(b'\xff',1)[0].decode('ascii')
 commands=[x for x in text.splitlines() if x and not x.startswith(('#','%'))]
 if any(not allowed.fullmatch(x) for x in commands):raise ValueError('Unexpected script command')
 loads=[x.split() for x in commands if x.startswith('filepartload ')]
 if [(int(x[3],16),int(x[4],16)) for x in loads]!=[(x['offset'],x['size']) for x in m['segments']]:raise ValueError('Script load offsets differ from verified segments')
 erases=[x.split()[2] for x in commands if x.startswith('mmc erase.p ')]
 if erases!=m['erase_partitions']:raise ValueError('Script erase scope differs from manifest')
 if m['kind']!='probe':
  writes=[x for x in commands if x.startswith(('mmc unlzo','mmc write.p'))]
  expected=[];seen_system=False
  for rec in m['segments']:
   if rec['partition']=='system':
    expected.append(f"mmc unlzo{'.cont' if seen_system else ''} {RAM} {rec['size']:#x} system");seen_system=True
   elif rec['partition']=='vbmeta':expected.append(f"mmc write.p {RAM} vbmeta {rec['size']:#x}")
   else:raise ValueError('Unexpected destination partition')
  if writes!=expected:raise ValueError('Script write sequence differs from verified segments')
 if m['kind']=='probe' and any(x.startswith(('mmc','setenv','saveenv')) for x in commands):raise ValueError('Probe changes persistent state')
 if sha(out)!=m['sha256']:raise ValueError('Container digest')
 report={'kind':m['kind'],'header_crc_valid':True,'payload_crc_valid':True,
   'all_partition_round_trips_match':True,'script_scope_checked':True,
   'sha256':m['sha256'],'bytes':size,'unpacked_bytes':unpacked,'hardware_tested':False}
 out.with_suffix('.verification.json').write_text(json.dumps(report,indent=2))
 return report

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['pack','probe','verify'])
 p.add_argument('--out',type=pathlib.Path,required=True);p.add_argument('--kind',choices=['android11','stock'])
 p.add_argument('--system',type=pathlib.Path);p.add_argument('--vbmeta',type=pathlib.Path);p.add_argument('--lzop',type=pathlib.Path)
 p.add_argument('--clean-data',action='store_true');a=p.parse_args()
 if a.command=='probe':print(json.dumps(make(a.out,'probe'),indent=2))
 elif a.command=='pack':
  if not all((a.kind,a.system,a.vbmeta,a.lzop)):p.error('pack requires kind, system, vbmeta and lzop')
  make(a.out,a.kind,a.system,a.vbmeta,a.lzop,a.clean_data)
 else:print(json.dumps(verify(a.out,a.lzop),indent=2))
