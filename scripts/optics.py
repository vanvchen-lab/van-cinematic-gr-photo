"""Layered, energy-weighted aperture blur for a registered signed depth map."""
import numpy as np
from PIL import Image


def disk(radius):
    r = int(np.ceil(radius))
    y,x = np.mgrid[-r:r+1,-r:r+1]
    kernel = np.clip(radius+.5-np.hypot(x,y),0,1).astype(np.float32)
    return kernel/kernel.sum()


def aperture(photo,depth,radius):
    try:
        from native_runtime import opencv
        cv2 = opencv()
    except ImportError as exc:
        raise ValueError("depth map needs opencv, run full setup") from exc
    if depth.mode!='L' or depth.size!=photo.size:
        raise ValueError("depth map must be aligned grayscale")
    # 128 is the focal plane. The narrow in-focus band tolerates mask resampling.
    radius = min(64.,max(1.,radius))
    out = photo.copy()
    h,w = photo.height,photo.width
    pad = int(np.ceil(radius))+2
    from safeguards import BAND_ROWS
    rows=BAND_ROWS.get()
    for y in range(0,h,rows):
        top,end = max(0,y-pad),min(h,y+rows+pad)
        box = (0,top,w,end)
        distance = (np.asarray(depth.crop(box),np.float32)-128)/127
        src = np.asarray(photo.crop(box),np.float32)/255
        linear = src**2.2
        core = slice(y-top,min(y+rows,h)-top)
        result = linear[core].copy()
        for sign,scale in ((-1,1.),(1,.65)):
            z = np.clip((sign*distance-.035)/.965,0,1)
            if not z[core].any():
                continue
            # Split foreground and background before convolution. Blend four
            # radius bands continuously in linear light to avoid visible steps.
            for i in range(1,5):
                alpha = np.maximum(0,1-np.abs(z[core]*4-i))
                if not alpha.any():
                    continue
                support = np.clip(z*4,0,1)*np.clip(1.5-np.abs(4*z-i),0,1)
                packed = np.dstack((linear*support[...,None],support))
                mean = cv2.filter2D(packed,-1,disk(radius*scale*i/4))[core]
                strength = alpha*np.minimum(1,mean[:,:,3]*8)
                light = mean[:,:,:3]/np.maximum(1e-6,mean[:,:,3:])
                result += (light-linear[core])*strength[...,None]
        rgb = np.rint(255*np.clip(result,0,1)**(1/2.2)).astype('uint8')
        out.paste(Image.fromarray(rgb),(0,y))
    return out

from depth_config import MODEL, SHA

def relative_depth(photo, model=None):
    import hashlib
    import vision
    try:
        from native_runtime import opencv
        cv2 = opencv()
    except ImportError as exc:
        raise ValueError("automatic depth needs full setup") from exc
    model = model or vision.models()/MODEL
    if not model.is_file():
        raise ValueError("missing MiDaS, install with setup --depth or supply depth PNG")
    with model.open('rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest()!=SHA:
            raise ValueError("invalid MiDaS model")
    scale=256/max(photo.size)
    w,h=(max(1,round(n*scale)) for n in photo.size)
    x,y=(256-w)//2,(256-h)//2
    pixels=np.asarray(photo.resize((w,h),Image.Resampling.BICUBIC))
    guide=np.pad(pixels,((y,256-h-y),(x,256-w-x),(0,0)),mode="edge")
    try:
        # Load bytes so automatic depth also works when the skill lives below
        # a non-ASCII Windows directory.
        net = cv2.dnn.readNetFromONNX(model.read_bytes())
        net.setInput(cv2.dnn.blobFromImage(guide,1/255))
        depth = net.forward().reshape(256,256)
        if hasattr(cv2,'ximgproc'):
            depth = cv2.ximgproc.guidedFilter(guide,depth,3,64.)
    except cv2.error as exc:
        raise ValueError("MiDaS inference failed") from exc
    if not np.isfinite(depth).all():
        raise ValueError("invalid depth field")
    return depth[y:y+h,x:x+w]


def estimate(photo, lock, model=None):
    """Estimate depth without stretching geometry, then anchor to a reviewed mask."""
    if lock.mode!='L' or lock.size!=photo.size or lock.getextrema()!=(0,255):
        raise ValueError("need aligned black and white subject lock")
    depth=relative_depth(photo,model)
    core = np.asarray(lock.resize(depth.shape[::-1],Image.Resampling.BOX))>=220
    if core.sum()<16 or not np.isfinite(depth).all():
        raise ValueError("insufficient focus evidence")
    focal = np.median(depth[core])
    spread = np.percentile(abs(depth-focal),95)
    if spread<1e-4:
        raise ValueError("flat depth field")
    # Blend against the fixed focal plane after upsampling, avoiding soft
    # interpolation of the lock itself. Process tall images in bounded rows.
    field = Image.fromarray(np.clip(128+127*(depth-focal)/spread,0,255).astype('uint8'))
    field = field.resize(photo.size,Image.Resampling.BILINEAR)
    return Image.composite(Image.new('L',photo.size,128),field,lock)
