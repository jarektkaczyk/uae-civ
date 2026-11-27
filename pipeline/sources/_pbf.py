"""A small OpenStreetMap PBF reader using only the standard library.

Not a source (the registry ignores modules without one). It reads the file blob by blob, decompresses each
blob with zlib and decodes the protobuf messages by hand. Three passes keep memory small:

* `relations(path)`  - every relation as {id, tags, members: [(type, ref, role)]}
* `ways(path, want)` - ways whose id is in `want` or whose tags `keep(tags)` accepts, with their node refs
* `nodes(path, ids, tagged)` - coordinates of the node ids in `ids`, and every node that carries tags `tagged`
  accepts

PBF layout (https://wiki.openstreetmap.org/wiki/PBF_Format): a sequence of [4-byte big-endian length]
[BlobHeader][Blob]; a Blob holds one zlib-compressed PrimitiveBlock with a string table, a granularity and groups
of dense nodes, ways and relations.
"""

from __future__ import annotations

import struct
import zlib
from typing import Callable, Iterator


def _varint(buf: bytes, pos: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if b < 0x80:
            return result, pos
        shift += 7


def _fields(buf: bytes) -> Iterator[tuple[int, int, object]]:
    """(field number, wire type, value) of a message; length-delimited values are `bytes` slices."""
    pos, n = 0, len(buf)
    while pos < n:
        key, pos = _varint(buf, pos)
        field, wt = key >> 3, key & 7
        if wt == 0:
            v, pos = _varint(buf, pos)
        elif wt == 2:
            ln, pos = _varint(buf, pos)
            v = buf[pos:pos + ln]
            pos += ln
        elif wt == 1:
            v = buf[pos:pos + 8]
            pos += 8
        elif wt == 5:
            v = buf[pos:pos + 4]
            pos += 4
        else:
            raise ValueError(f"unsupported protobuf wire type {wt}")
        yield field, wt, v


def _packed(buf: bytes) -> list[int]:
    out, pos, n = [], 0, len(buf)
    while pos < n:
        v, pos = _varint(buf, pos)
        out.append(v)
    return out


def _zigzag(v: int) -> int:
    return (v >> 1) ^ -(v & 1)


def _packed_delta(buf: bytes) -> list[int]:
    out, acc, pos, n = [], 0, 0, len(buf)
    while pos < n:
        v, pos = _varint(buf, pos)
        acc += (v >> 1) ^ -(v & 1)
        out.append(acc)
    return out


def blobs(path) -> Iterator[bytes]:
    """Decompressed PrimitiveBlock bytes of every OSMData blob."""
    with open(path, "rb") as f:
        while True:
            head = f.read(4)
            if len(head) < 4:
                return
            (hl,) = struct.unpack(">I", head)
            btype, size = None, 0
            for field, _, v in _fields(f.read(hl)):
                if field == 1:
                    btype = v.decode()
                elif field == 3:
                    size = v
            data = f.read(size)
            if btype != "OSMData":
                continue
            raw = None
            for field, _, v in _fields(data):
                if field == 1:
                    raw = v
                elif field == 3:
                    raw = zlib.decompress(v)
            if raw is not None:
                yield raw


def header_timestamp(path) -> str | None:
    """Replication timestamp of the extract (field 32 of the OSMHeader, seconds since 1970) as ISO text."""
    import datetime

    with open(path, "rb") as f:
        (hl,) = struct.unpack(">I", f.read(4))
        size = 0
        for field, _, v in _fields(f.read(hl)):
            if field == 3:
                size = v
        data = f.read(size)
    raw = None
    for field, _, v in _fields(data):
        if field == 1:
            raw = v
        elif field == 3:
            raw = zlib.decompress(v)
    for field, _, v in _fields(raw or b""):
        if field == 32:
            return datetime.datetime.fromtimestamp(v, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return None


def _block(raw: bytes):
    """(string table, granularity, lat_offset, lon_offset, [group bytes])."""
    strings, groups, gran, lat_off, lon_off = [], [], 100, 0, 0
    for field, wt, v in _fields(raw):
        if field == 1:
            strings = [b.decode("utf-8", "replace") for f2, _, b in _fields(v) if f2 == 1]
        elif field == 2:
            groups.append(v)
        elif field == 17:
            gran = v
        elif field == 19:
            lat_off = _zigzag(v) if v >= 1 << 63 else v
        elif field == 20:
            lon_off = _zigzag(v) if v >= 1 << 63 else v
    return strings, gran, lat_off, lon_off, groups


def _tags(strings, keys_b, vals_b) -> dict:
    return {strings[k]: strings[v] for k, v in zip(_packed(keys_b), _packed(vals_b))}


def relations(path) -> Iterator[dict]:
    for raw in blobs(path):
        strings, _, _, _, groups = _block(raw)
        for g in groups:
            for field, _, v in _fields(g):
                if field != 4:
                    continue
                rid, keys, vals, roles, mems, types = 0, b"", b"", b"", b"", b""
                for f2, _, x in _fields(v):
                    if f2 == 1:
                        rid = x
                    elif f2 == 2:
                        keys = x
                    elif f2 == 3:
                        vals = x
                    elif f2 == 8:
                        roles = x
                    elif f2 == 9:
                        mems = x
                    elif f2 == 10:
                        types = x
                yield {"id": rid, "tags": _tags(strings, keys, vals),
                       "members": list(zip(_packed(types), _packed_delta(mems), [strings[i] for i in _packed(roles)]))}


def ways(path, want: set[int], keep: Callable[[dict], bool]) -> Iterator[dict]:
    for raw in blobs(path):
        strings, _, _, _, groups = _block(raw)
        for g in groups:
            for field, _, v in _fields(g):
                if field != 3:
                    continue
                wid, keys, vals, refs = 0, b"", b"", b""
                for f2, _, x in _fields(v):
                    if f2 == 1:
                        wid = x
                    elif f2 == 2:
                        keys = x
                    elif f2 == 3:
                        vals = x
                    elif f2 == 8:
                        refs = x
                if wid in want:
                    tags = _tags(strings, keys, vals)
                elif keys:
                    tags = _tags(strings, keys, vals)
                    if not keep(tags):
                        continue
                else:
                    continue
                yield {"id": wid, "tags": tags, "refs": _packed_delta(refs)}


def nodes(path, ids: set[int], tagged: Callable[[dict], bool]) -> Iterator[tuple[int, float, float, dict | None]]:
    """(id, lon, lat, tags or None) of nodes in `ids` and of tagged nodes that `tagged(tags)` accepts."""
    for raw in blobs(path):
        strings, gran, lat_off, lon_off, groups = _block(raw)
        for g in groups:
            for field, _, v in _fields(g):
                if field != 2:
                    continue
                dn_ids = dn_lat = dn_lon = kv = b""
                for f2, _, x in _fields(v):
                    if f2 == 1:
                        dn_ids = x
                    elif f2 == 8:
                        dn_lat = x
                    elif f2 == 9:
                        dn_lon = x
                    elif f2 == 10:
                        kv = x
                nid_l, lat_l, lon_l = _packed_delta(dn_ids), _packed_delta(dn_lat), _packed_delta(dn_lon)
                kvs = _packed(kv) if kv else []
                kpos = 0
                for i, nid in enumerate(nid_l):
                    tags = None
                    if kvs:
                        t = {}
                        while kvs[kpos] != 0:
                            t[strings[kvs[kpos]]] = strings[kvs[kpos + 1]]
                            kpos += 2
                        kpos += 1
                        if t:
                            tags = t
                    want = nid in ids
                    if tags is not None and tagged(tags):
                        want = True
                    else:
                        tags = tags if want else None
                    if want:
                        yield (nid, 1e-9 * (lon_off + gran * lon_l[i]), 1e-9 * (lat_off + gran * lat_l[i]), tags)
