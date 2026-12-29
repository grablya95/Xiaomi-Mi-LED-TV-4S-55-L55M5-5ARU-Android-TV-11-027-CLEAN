"""Sign, check and package the complete system partition as a clean USB release."""
from pathlib import Path
import hashlib,json,os,sys
import avbtool as av
from edit_system import APKS, INIT, require, avb, run, sha
from mstar_usb import make, verify

NAME='Xiaomi-Mi-LED-TV-4S-55-L55M5-5ARU-Android-TV-11-027-CLEAN'
KEY='testkey_rsa4096.pem'
def parse(path):
    i=av.ImageHandler(path, read_only=True)
    footer,header,desc,_=av.Avb()._parse_image(i)
    i.seek(footer.vbmeta_offset if footer else 0)
    blob=i.read(header.SIZE+header.authentication_data_block_size+header.auxiliary_data_block_size)
    require(header.flags==header.rollback_index==0 and av.verify_vbmeta_signature(header,blob),'Signature or metadata mismatch')
    start=header.SIZE+header.authentication_data_block_size+header.public_key_offset
    require(blob[start:start+header.public_key_size]==Path('build.avbpubkey').read_bytes(),'Public key mismatch')
    return desc

def stable(desc):
    return {x.partition_name:x.encode() for x in desc if isinstance(x,(av.AvbChainPartitionDescriptor,av.AvbHashDescriptor))}

def main():
    require(sha('dtbo.img')=='178afedd4b673dba7ed14efdab168488578f9475d6a0808761a95a0fae361151','Wrong dtbo')
    require(sha('stock-vbmeta.img')=='915db852bc9ed8cfcab5a5cdc083338e70985172cf1f98ab3ebcb8f323d737fd','Wrong PI.5925')
    require(sha('vbmeta026.img')=='5a2d059672da396a18363361f08b6e8471b4aa695c48ebace5b94bf612a2697d','Wrong base metadata')
    avb('extract_public_key','--key',KEY,'--output','build.avbpubkey')
    ref=stable(parse('stock-vbmeta.img'))
    require(ref==stable(parse('vbmeta026.img')) and set(ref)=={'boot','recovery','vendor','dtbo'},'Expected stock AVB chains')
    keep=b''.join(ref.values())
    h=av.AvbVBMetaHeader()
    h.descriptors_offset=0
    h.descriptors_size=len(keep)
    h.auxiliary_data_block_size=(len(keep)+63)//64*64
    Path('preserved.avb').write_bytes(h.encode()+keep.ljust(h.auxiliary_data_block_size,b'\0'))
    require(Path('system.img').stat().st_size==1547964416,'Use edited ext4 without AVB footer')
    run('e2fsck','-fn','system.img')
    common=['--key',KEY,'--algorithm','SHA256_RSA4096']
    avb('add_hashtree_footer','--image','system.img','--partition_name','system',
        '--partition_size','1572864000',*common,'--hash_algorithm','sha256','--do_not_generate_fec','--salt',os.urandom(32).hex())
    avb('make_vbmeta_image','--output','vbmeta.img',*common,'--padding_size','8192',
        '--include_descriptors_from_image','preserved.avb','--include_descriptors_from_image','system.img',
        '--setup_rootfs_from_kernel','system.img','--kernel_cmdline','androidboot.init_fatal_reboot_target=recovery')
    avb('verify_image','--image','system.img','--key',KEY)
    chain=[]
    for slot,part in enumerate(('boot','recovery','vendor'),1):
        chain+=['--expected_chain_partition',f'{part}:{slot}:build.avbpubkey']
    avb('verify_image','--image','vbmeta.img','--key',KEY,*chain)
    desc=parse('vbmeta.img')
    require(ref==stable(desc),'OEM descriptors changed')
    tree,=[d for d in desc if isinstance(d,av.AvbHashtreeDescriptor)]
    require(tree.partition_name=='system' and tree.image_size==1547964416 and tree.flags==0,'Bad tree')
    cmd=[d.kernel_cmdline for d in desc if isinstance(d,av.AvbKernelCmdlineDescriptor)]
    require(len(cmd)==3 and tree.root_digest.hex() in cmd[0] and tree.salt.hex() in cmd[0] and
           cmd[2]=='androidboot.init_fatal_reboot_target=recovery','dm-verity mismatch')
    print('Factory chains and dm-verity command line OK',flush=True)
    image=Path(NAME+'.bin')
    lzo='lzop.exe' if os.name=='nt' else 'lzop'
    manifest=make(image,'android11','system.img','vbmeta.img',lzo,wipe=True)
    require(manifest['erase_partitions']==['system','vbmeta','userdata','cache'],'Expected clean flash')
    result=verify(image,lzo)
    result.update(dict(version='027 CLEAN',android=11,model='L55M5-5ARU',codename='nino',soc='m7322',
        base_vendor='Xiaomi/nino/nino:9/PI/5925:user/release-keys',system_apk_sha256=APKS,
        init_sha256=INIT,hardware_tested=False,system_avb_verified=True,vbmeta_verified=True,
        stock_boot_recovery_vendor_chain_descriptors_unchanged=True,stock_dtbo_verified=True,
        avb_flags=0,development_key=True,ext4_checked=True))
    image.with_suffix('.verification.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))
if __name__=='__main__':
    main()
