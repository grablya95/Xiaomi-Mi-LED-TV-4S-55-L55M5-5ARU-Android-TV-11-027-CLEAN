"""Build 027 from the pinned 026 release image, offline, in a private staging directory.
No device access. This script expects a binary-compatible signed system and two signed APKs.
"""
from pathlib import Path
import hashlib, mmap, os, shutil, struct, subprocess, sys
from ext4_read import Ext4

BASE = 'dfaa3652bffe2640d40b51d24b536dbd7f5a1d15a2980632c641728028f7f406'
TIS = '/system/priv-app/MtkTvInput/MtkTvInput.apk'
ARB = '/system/app/Arbitratorservice/Arbitratorservice.apk'
APKS = {TIS: 'ea3ffe07d39a6aeb3a70b98be6d1bd1d422bb46f9655f603621c1e7671af730a',
        ARB: 'c6e1f5085e5fc4a72ce04de287af0bd1bd600481bf0d1dd054b9d9c93e9959b4'}
REMOVE = ['/adb_keys', '/system/etc/init/nino-bootlog.rc', '/system/etc/nino-bootlog.sh',
          '/sbin/nino-earlylog', '/nino-diagnostic-usb']
INIT = '29671bc4311563459a587e1e9c5c768550273dd83d00c0a096d62bc8666c3ab1'
def require(ok, message):
    if not ok:
        raise ValueError(message)
def sha(file):
    with open(file, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()
def read(fs,path):
    return fs.contents(fs.lookup(path))
def run(*args):
    subprocess.run(args,check=True)
def avb(*args):
    run(sys.executable,'avbtool.py',*args)
def replace_once(data, old, new):
    require(data.count(old)==1, 'Unexpected build properties')
    return data.replace(old,new)

def zero_free(path):
    # Pinned filesystem: 4 KiB blocks, 32-byte group descriptors, no journal or flex_bg.
    # A free bitmap bit never grants permission to touch allocated blocks.
    with open(path,'r+b') as f, mmap.mmap(f.fileno(),0) as img:
        sb=img[1024:2048]
        total=struct.unpack_from('<I',sb,4)[0]
        expected=struct.unpack_from('<I',sb,12)[0]
        bpg=struct.unpack_from('<I',sb,32)[0]
        require((total,bpg,len(img))==(377921,32768,1547964416),'Unexpected layout')
        require(struct.unpack_from('<III',sb,92)==(0x28,0x42,0x7b),'Unexpected ext4 features')
        groups=[]
        for start in range(0,total,bpg):
            bb,_,_,free,_,_,flags=struct.unpack_from('<IIIHHHH',img,4096+32*(start//bpg))
            require(not flags & 2 and start<=bb<start+bpg,'Uninitialized block group')
            bitmap=img[bb*4096:(bb+1)*4096]
            holes=[start+j for j in range(min(bpg,total-start)) if not bitmap[j>>3] & (1<<(j&7))]
            require(len(holes)==free and bb not in holes,'Bad free block count')
            groups.extend(holes)
        require(len(groups)==expected,'Incorrect free space')
        zero=bytes(4096)
        for b in groups:
            img[b*4096:(b+1)*4096]=zero
        img.flush()
        print('Free blocks cleared:',len(groups),flush=True)

def main():
    require(sha('base.img')==BASE,'026 input mismatch')
    require(sha('init027')==INIT,'Unexpected init binary')
    require(sha('avbtool.py')=='e5a664a38db623da00f080219bc0ee60a640a9dc4a872803616fae4938ac749b','avbtool mismatch')
    for path,h in APKS.items():
        require(sha(Path(path).name)==h,'APK mismatch')
    require(not Path('system.img').exists(),'Use an empty work directory for output')
    shutil.copyfile('base.img','system.img')
    avb('verify_image','--image','system.img','--key','testkey_rsa4096.pem')
    avb('erase_footer','--image','system.img')
    run('e2fsck','-fn','system.img')
    base=Ext4('base.img')
    build=read(base,'/system/build.prop').decode()
    for before,after in [
        ('Nino Android 11 014 - privileged permission allowlist fix','Nino Android 11 027 CLEAN - HDMI Audio'),
        ('nino_port_014:userdebug','nino_port_027:userdebug'),
        ('ro.nino.port.stage=bringup-014','ro.nino.port.stage=clean-027'),
        ('ro.nino.build.version=026','ro.nino.build.version=027'),
        ('ro.nino.build.diagnostic=usb026','ro.nino.build.diagnostic=off')]:
        build=replace_once(build,before,after)
    default=read(base,'/system/etc/prop.default').decode()
    default=replace_once(default,'ro.debuggable=1','ro.debuggable=0')
    default=replace_once(default,'persist.sys.usb.config=adb','persist.sys.usb.config=none')
    product=read(base,'/system/product/build.prop').decode()
    # These product defaults supersede PI.5925 vendor defaults on a fresh /data.
    product+='\n# Nino clean install, no pre-authorised host or debug listener\n'
    product+='service.adb.tcp.port=-1\npersist.adb.tcp.port=-1\npersist.service.adb.enable=0\npersist.sys.usb.config=none\n'
    for name,content in [('build027.prop',build),('default027.prop',default),('product027.prop',product)]:
        require('ro.adb.secure=1\n' in content,'ADB auth missing')
        Path(name).write_bytes(content.encode())
    for label in ('system_file','init_exec'):
        Path(label+'.label').write_bytes(('u:object_r:'+label+':s0\0').encode())
    ops=[]
    def attr(path,mode,gid=0,label='system_file'):
        ops.extend([f'set_inode_field {path} uid 0',f'set_inode_field {path} gid {gid}',
                    f'set_inode_field {path} mode {mode}',f'ea_set -f {label}.label {path} security.selinux'])
    def install(path,source,mode='0100644',gid=0,label='system_file',new=False):
        if not new: ops.append('rm '+path)
        directory,basename=path.rsplit('/',1)
        ops.extend(['cd '+(directory or '/'),'write '+source+' '+basename,'cd /'])
        attr(path,mode,gid,label)
    for path in REMOVE:
        ops.append(('rmdir ' if path=='/nino-diagnostic-usb' else 'rm ')+path)
    install('/init','init027','0100750',2000,'init_exec')
    install('/system/build.prop','build027.prop','0100600')
    install('/system/etc/prop.default','default027.prop','0100600')
    install('/system/product/build.prop','product027.prop','0100600')
    install(TIS,'MtkTvInput.apk')
    parent=ARB.rsplit('/',1)[0]
    ops.append('mkdir '+parent)
    attr(parent,'040755')
    install(ARB,'Arbitratorservice.apk',new=True)
    Path('commands.txt').write_bytes(('\n'.join(ops)+'\n').encode())
    p=subprocess.run(['debugfs','-w','-f','commands.txt','system.img'],capture_output=True,check=True)
    Path('edit.log').write_bytes(p.stdout+p.stderr)
    require(not p.stderr.splitlines()[1:],p.stderr.decode(errors='replace'))
    run('e2fsck','-fn','system.img')
    zero_free('system.img')
    run('e2fsck','-fn','system.img')
    fs=Ext4('system.img')
    expected={TIS:('MtkTvInput.apk',0o100644),ARB:('Arbitratorservice.apk',0o100644),
              '/init':('init027',0o100750),'/system/build.prop':('build027.prop',0o100600),
              '/system/etc/prop.default':('default027.prop',0o100600),
              '/system/product/build.prop':('product027.prop',0o100600),parent:(None,0o40755)}
    for path,(name,mode) in expected.items():
        node=fs.inode(fs.lookup(path))
        label=Path(('init_exec' if path=='/init' else 'system_file')+'.label').read_bytes()
        require(struct.unpack_from('<HH',node)==(mode,0) and struct.unpack_from('<H',node,24)[0]==(2000 if path=='/init' else 0),'Mode/owner '+path)
        require(label in node[160:] and b'selinux' in node[160:],'SELinux '+path)
        if name:require(read(fs,path)==Path(name).read_bytes(),'Contents '+path)
    before={p:(n,k) for p,n,k in base.walk()}
    after={p:(n,k) for p,n,k in fs.walk()}
    require(set(before)-set(after)==set(REMOVE) and set(after)-set(before)=={parent,ARB},'Unexpected tree delta')
    for path,(i,k) in after.items():
        if path in expected or k==2:continue
        require(before[path]==(i,k) and fs.contents(i)==base.contents(i),'Unexpected change '+path)
    with mmap.mmap(fs.file.fileno(),0,access=mmap.ACCESS_READ) as img:
        for marker in (read(base,'/adb_keys').split()[0][:100],b'USB serial=',b'NINO EARLY BOOT LOGGER',
                       b'BEGIN PRIVATE KEY-----',b'BEGIN RSA PRIVATE KEY-----',b'ro.nino.build.diagnostic=usb026'):
            require(img.find(marker)==-1,'Prior diagnostic or sensitive marker detected')
    fs.file.close()
    base.file.close()
    print('System delta, ownership, SELinux labels and removed diagnostics verified.')
if __name__=='__main__':
    main()
