"""Bounded, lossless compatibility pass for older grid HEIC writers.

Some encoders emit a byte-identical hvcC/ispe item property for every tile.
Only called after libheif itself reports its ipco child-count limit. Do NOT
relax codec limits: coalesce identical definitions, preserving each item's
ordered associations/essential flags, image data, and absolute byte offsets.
"""
from struct import pack, unpack_from

MAX_REPACK_BYTES = 64 * 1024 * 1024
MAX_META = 4 * 1024 * 1024
MAX_BOXES = 4096


def _require(ok, why):
    if not ok:
        raise ValueError("HEIF duplicate-property compatibility: " + why)


def _boxes(data, start, end):
    # Only ordinary bounded 32-bit boxes are supported on the exceptional path.
    # Large/zero-size and unknown layouts fail closed, never guessed.
    out = []
    while start < end:
        _require(end-start >= 8 and len(out) < MAX_BOXES, "invalid box table")
        n, kind = unpack_from(">I4s", data, start)
        _require(8 <= n <= end-start, "invalid or unsupported box size")
        out.append((kind, start, start+n))
        start += n
    return out


def _one(boxes, kind):
    selected = [(a,b) for tag,a,b in boxes if tag == kind]
    _require(len(selected) == 1, "missing or repeated " + kind.decode("ascii"))
    return selected[0]


def _associations(data, a, end):
    p = a+8
    _require(end-p >= 8, "truncated ipma")
    vf, items = unpack_from(">II", data, p)
    version, flags = vf >> 24, vf & 0xffffff
    _require(version in (0,1) and flags in (0,1) and items <= MAX_BOXES, "unsupported ipma")
    id_bytes = (2,4)[version]
    width = 1 + flags
    essential = 1 << (width*8-1)
    p += 8
    total = 0
    for _ in range(items):
        _require(p+id_bytes < end, "truncated item association count")
        item = int.from_bytes(data[p:p+id_bytes], "big")
        p += id_bytes
        n = data[p]
        p += 1
        total += n
        _require(total <= 65536 and p+n*width <= end, "invalid association count")
        for _ in range(n):
            x = int.from_bytes(data[p:p+width], "big")
            index = x & (essential-1)
            yield item, p, width, x & essential, index
            p += width
    _require(p == end, "trailing ipma data")


def compact_grid_properties(original):
    _require(0 < len(original) <= MAX_REPACK_BYTES, "input exceeds compatibility budget")
    top = _boxes(original,0,len(original))
    _require(top and top[0][0]==b"ftyp" and
             all(k in (b"ftyp",b"meta",b"mdat",b"free",b"skip",b"wide") for k,_,_ in top),
             "unsupported file layout")
    _one(top,b"ftyp")
    ma,me = _one(top,b"meta")
    _require(12 <= me-ma <= MAX_META and original[ma+8:ma+12] == bytes(4), "unsupported meta")
    meta = _boxes(original,ma+12,me)
    _require(all(k in (b"hdlr",b"pitm",b"iloc",b"iinf",b"iprp",b"idat",b"iref",b"free") for k,_,_ in meta),
             "unsupported meta layout")
    pa,pe = _one(meta,b"iprp")
    props = _boxes(original,pa+8,pe)
    _require(props and props[0][0]==b"ipco" and all(k==b"ipma" for k,_,_ in props[1:])
             and len(props)>=2, "unsupported iprp layout")
    ca,ce = _one(props,b"ipco")
    items = _boxes(original,ca+8,ce)
    _require(len(items)>100, "not an overfull ipco")
    # Other known properties may depend on item ordering. Leave each one intact.
    allowed = (b"ispe",b"hvcC",b"pixi",b"colr",b"irot",b"imir",b"clap",b"auxC",b"pasp")
    seen, kept, mapping = {}, [], [0]
    for kind,a,e in items:
        _require(kind in allowed, "unsupported property type")
        raw = bytes(original[a:e])
        prior = seen.get(raw) if kind in (b"ispe",b"hvcC") else None
        if prior is None:
            kept.append(raw)
            prior = len(kept)
            if kind in (b"ispe",b"hvcC"):
                seen[raw] = prior
        mapping.append(prior)
    _require(len(kept)<=100, "unique properties still exceed the codec limit")
    payload = b"".join(kept)
    new_size = 8 + len(payload)
    rest = ce-ca-new_size
    _require(rest>=8, "insufficient padding")
    data = bytearray(original)
    for _,a,e in props[1:]:
        for _,p,width,essential,index in _associations(data,a,e):
            _require(index < len(mapping), "invalid property index")
            data[p:p+width] = (essential | mapping[index]).to_bytes(width,"big")
    # iprp contains exactly ipco + ipma; put the free box at the meta level.
    # This preserves every media/idat offset and is recognized by strict demuxers.
    associations = data[ce:pe]
    new_ipco = pack(">I4s",new_size,b"ipco")+payload
    new_iprp = pack(">I4s",pe-pa-rest,b"iprp")+new_ipco+associations
    data[pa:pe] = new_iprp+pack(">I4s",rest,b"free")+bytes(rest-8)
    return data


def primary_has_transform(stream):
    """Find irot/imir on the primary item, never by searching compressed pixels.

    Called only when the codec reset a real EXIF orientation. An EXIF-only
    image still needs transposition; a container-transformed image does not.
    """
    end = stream.seek(0, 2)
    offset = count = 0
    meta = None
    while offset < end:
        stream.seek(offset)
        head = stream.read(8)
        _require(len(head)==8 and count<MAX_BOXES, "invalid file header")
        length, kind = unpack_from(">I4s",head)
        header = 8
        if length == 1:
            large = stream.read(8)
            _require(len(large)==8, "truncated extended header")
            length = unpack_from(">Q",large)[0]
            header = 16
        elif length==0:
            length=end-offset
        _require(header<=length<=end-offset, "invalid file extent")
        if kind==b"meta":
            _require(meta is None and 4<=length-header<=MAX_META, "unsupported meta")
            meta = stream.read(length-header)
        offset += length
        count += 1
    _require(meta is not None and meta[:4]==bytes(4), "missing or unsupported meta")
    boxes = _boxes(meta,4,len(meta))
    a,e = _one(boxes,b"pitm")
    _require(e-a in (14,16), "unsupported primary item layout")
    version=meta[a+8]
    _require(version in (0,1) and e-a==(14,16)[version], "unsupported primary item version")
    primary=int.from_bytes(meta[a+12:e],"big")
    a,e = _one(boxes,b"iprp")
    props=_boxes(meta,a+8,e)
    a,e = _one(props,b"ipco")
    table=[None]+[tag for tag,_,_ in _boxes(meta,a+8,e)]
    if b"irot" not in table and b"imir" not in table:
        return False
    for tag,a,e in props:
        if tag!=b"ipma":
            continue
        for item,_,_,_,idx in _associations(meta,a,e):
            _require(idx<len(table), "invalid property index")
            if item==primary and table[idx] in (b"irot",b"imir"):
                return True
    return False
