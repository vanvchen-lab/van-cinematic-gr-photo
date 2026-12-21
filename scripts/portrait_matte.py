"""Optional second portrait matte. Run only on inferred masks, before manual edits."""
from functools import lru_cache
import hashlib
import sys
import numpy as np
from PIL import Image
from matte_config import MODEL, SHA


@lru_cache(maxsize=1)
def _session(path, identity):
    import onnxruntime as rt
    with path.open('rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest()!=SHA:
            raise ValueError("invalid MODNet model")
    opts=rt.SessionOptions()
    opts.intra_op_num_threads=2
    opts.inter_op_num_threads=1
    return rt.InferenceSession(str(path),sess_options=opts,providers=['CPUExecutionProvider'])


def infer(photo, path):
    stat=path.stat()
    net=_session(path,(stat.st_ino,stat.st_size,stat.st_ctime_ns,stat.st_mtime_ns))
    scale=min(512/min(photo.size),1024/max(photo.size))
    size=tuple(32*max(1,round(scale*n/32)) for n in photo.size)
    x=np.asarray(photo.resize(size,Image.Resampling.BILINEAR),np.float32)/127.5-1
    feed=np.ascontiguousarray(x.transpose(2,0,1)[None])
    matte=net.run(None,{net.get_inputs()[0].name:feed})[0].squeeze()
    if matte.shape!=size[::-1] or not np.isfinite(matte).all():
        raise ValueError('invalid MODNet output')
    # Suppress tiny residual nonzero predictions on clear background.
    alpha=np.clip((matte-.025)/.95,0,1)
    return Image.fromarray(np.rint(255*alpha).astype('uint8')).resize(photo.size,Image.Resampling.BILINEAR)


def consensus(base, detail):
    import cv2
    a,b=np.asarray(base),np.asarray(detail)
    core=a>=128
    second=b>=128
    common=(core&second).sum()
    print(f"matte_overlap={common/max(1,core.sum()):.3f},{common/max(1,second.sum()):.3f} "
          f"disagreement_box={Image.fromarray(core^second).getbbox()}",file=sys.stderr)
    if common<.80*core.sum() or common<.75*second.sum() or not common:
        print('matte_review=disagreement keep_semantic_mask',file=sys.stderr)
        return base
    # A portrait model can miss an entire person in a group. Keep every
    # disconnected region without adequate independent confirmation.
    count,labels,stats,_=cv2.connectedComponentsWithStats(core.astype('uint8'),8)
    overlap=np.bincount(labels[second],minlength=count)
    keep=overlap<.72*stats[:,cv2.CC_STAT_AREA]
    keep[0]=False
    radius=max(2,round(min(base.size)*.014))
    near=np.ones((2*radius+1,2*radius+1),np.uint8)
    support=cv2.dilate(a,near)
    refined=np.minimum(b,support)
    protected=cv2.dilate(keep[labels].astype('uint8'),near)>0
    refined[protected]=a[protected]
    print(f'matte=modnet review_components={int(keep.sum())}',file=sys.stderr)
    return Image.fromarray(refined)
