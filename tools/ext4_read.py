"""Small read-only ext4 reader for offline Android images (no mounting)."""
import argparse
import base64
import json
import struct


class Ext4:
    def __init__(self, path):
        self.file = open(path, "rb")
        superblock = self.read(1024, 1024)
        if struct.unpack_from("<H", superblock, 56)[0] != 0xEF53:
            raise ValueError("Not an ext4 filesystem")
        self.block_size = 1024 << struct.unpack_from("<I", superblock, 24)[0]
        self.inodes_per_group = struct.unpack_from("<I", superblock, 40)[0]
        self.inode_size = struct.unpack_from("<H", superblock, 88)[0]
        self.desc_size = max(32, struct.unpack_from("<H", superblock, 254)[0])
        self.desc_start = (2 if self.block_size == 1024 else 1) * self.block_size

    def read(self, offset, size):
        self.file.seek(offset)
        result = self.file.read(size)
        if len(result) != size:
            raise ValueError("Truncated filesystem read")
        return result

    def inode(self, number):
        group, index = divmod(number - 1, self.inodes_per_group)
        desc = self.read(self.desc_start + group * self.desc_size, self.desc_size)
        table = struct.unpack_from("<I", desc, 8)[0]
        if self.desc_size >= 64:
            table |= struct.unpack_from("<I", desc, 40)[0] << 32
        return self.read(table * self.block_size + index * self.inode_size, self.inode_size)

    def extents(self, node):
        magic, entries, _, depth, _ = struct.unpack_from("<HHHHI", node)
        if magic != 0xF30A or depth > 5 or 12 + entries * 12 > len(node):
            raise ValueError("Invalid extent node")
        result = []
        for index in range(entries):
            offset = 12 + index * 12
            if depth:
                _, lo, hi, _ = struct.unpack_from("<IIHH", node, offset)
                result.extend(self.extents(self.read(((hi << 32) | lo) * self.block_size, self.block_size)))
            else:
                logical, length, hi, lo = struct.unpack_from("<IHHI", node, offset)
                uninitialized = length > 32768
                length = length - 32768 if uninitialized else length
                result.append((logical, length, (hi << 32) | lo, uninitialized))
        return result

    def contents(self, number):
        node = self.inode(number)
        size = struct.unpack_from("<I", node, 4)[0] | (struct.unpack_from("<I", node, 108)[0] << 32)
        mode = struct.unpack_from("<H", node)[0]
        flags = struct.unpack_from("<I", node, 32)[0]
        if mode & 0xF000 == 0xA000 and size <= 60:
            return node[40:40 + size]
        if not flags & 0x80000:
            if size == 0:
                return b""
            if flags & 0x10000000:
                raise ValueError(f"Inline-data inode is not supported: {number}")
            # Older Android hardware images also use classic ext2 block maps,
            # including long symlinks that do not fit in i_block itself.
            def indirect(pointer, depth):
                if depth == 0:
                    yield pointer
                elif pointer == 0:
                    yield from (0 for _ in range((self.block_size // 4) ** depth))
                else:
                    table = self.read(pointer * self.block_size, self.block_size)
                    for (child,) in struct.iter_unpack("<I", table):
                        yield from indirect(child, depth - 1)
            pointers = struct.unpack_from("<15I", node, 40)
            def blocks():
                yield from pointers[:12]
                for depth, pointer in enumerate(pointers[12:], 1):
                    yield from indirect(pointer, depth)
            data = bytearray(size)
            for index, physical in enumerate(blocks()):
                start = index * self.block_size
                if start >= size:
                    break
                count = min(self.block_size, size - start)
                if physical:
                    data[start:start + count] = self.read(physical * self.block_size, count)
            return bytes(data)
        data = bytearray(size)
        for logical, length, physical, uninitialized in self.extents(node[40:100]):
            start = logical * self.block_size
            count = min(length * self.block_size, size - start)
            if count > 0 and not uninitialized:
                data[start:start + count] = self.read(physical * self.block_size, count)
        return bytes(data)

    def directory(self, number):
        data = self.contents(number)
        offset = 0
        while offset + 8 <= len(data):
            inode, record, name_len, kind = struct.unpack_from("<IHBB", data, offset)
            if record < 8 or record % 4 or offset + record > len(data):
                raise ValueError("Invalid directory entry")
            name = data[offset + 8:offset + 8 + name_len].decode("utf-8", "replace")
            if inode and name not in (".", ".."):
                yield name, inode, kind
            offset += record

    def lookup(self, path):
        current = 2
        for name in path.strip("/").split("/"):
            if name:
                current = next(inode for candidate, inode, _ in self.directory(current) if candidate == name)
        return current

    def walk(self, number=2, prefix="", visited=None):
        visited = set() if visited is None else visited
        if number in visited:
            return
        visited.add(number)
        for name, inode, kind in self.directory(number):
            path = prefix + "/" + name
            yield path, inode, kind
            if kind == 2:
                yield from self.walk(inode, path, visited)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("image")
    parser.add_argument("--cat")
    parser.add_argument("--base64")
    parser.add_argument("--match", default="")
    args = parser.parse_args()
    image = Ext4(args.image)
    if args.cat:
        print(image.contents(image.lookup(args.cat)).decode("utf-8", "replace"))
    elif args.base64:
        print(base64.b64encode(image.contents(image.lookup(args.base64))).decode("ascii"))
    else:
        print(json.dumps([{"path": path, "inode": inode, "kind": kind}
                          for path, inode, kind in image.walk() if args.match.lower() in path.lower()], indent=2))


if __name__ == "__main__":
    main()
