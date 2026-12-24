"""Score the composed, ungraded image. No filenames, network or EXIF needed."""
import os
import threading

import numpy as np
from PIL import Image

# Primary scene, preferred key light, brightness, contrast and RGB spread.
PROFILES = {
    "positive": ("street", "hard", .52,.25,.19),
    "negative": ("street", "soft", .46,.16,.10),
    "bleach": ("street", "hard", .40,.23,.08),
    "golden": ("sunset", "warm", .52,.22,.23),
    "bluehour": ("dusk", "cool", .31,.17,.14),
    "neon": ("night", "color", .23,.22,.18),
    "portrait": ("portrait", "side", .43,.24,.15),
    "alpine": ("land", "hard", .48,.24,.22),
    "window": ("backlit", "back", .34,.31,.10),
    "mono": ("gray", "soft", .43,.19,.03),
    "hardmono": ("gray", "hard", .46,.27,.03),
    "cross": ("street", "color", .37,.21,.32),
    "retro": ("street", "warm", .48,.19,.19),
    "flash": ("portrait", "spot", .26,.28,.13),
    "standard": ("street", "soft", .56,.17,.20),
    "vivid": ("land", "soft", .46,.14,.11),
    "softmono": ("gray", "soft", .65,.14,.02),
    "hicontrast": ("gray", "hard", .32,.22,.02),
    "hdrtone": ("backlit", "hard", .52,.34,.11),
    "cinema_yellow": ("night", "warm", .24,.21,.13),
    "cinema_green": ("night", "cool", .22,.18,.12),
    "gr_snap": ("street", "hard", .51,.24,.13),
    "gr_mist": ("backlit", "back", .56,.26,.16),
    "gr_night": ("night", "spot", .15,.17,.06),
    "sony_fl": ("land", "cool", .48,.20,.26),
    "sony_in": ("street", "soft", .62,.12,.09),
    "sony_sh": ("portrait", "soft", .69,.16,.14),
    "sony_vv2": ("street", "soft", .50,.17,.32),
    "canon_portrait": ("portrait", "soft", .49,.18,.14),
    "canon_detail": ("street", "side", .52,.21,.10),
    "canon_land": ("land", "soft", .54,.17,.19),
    "fuji_chrome": ("street", "side", .41,.22,.15),
    "fuji_velvia": ("land", "hard", .50,.23,.34),
    "fuji_eterna": ("dusk", "warm", .36,.18,.15),
    "fuji_reala": ("street", "hard", .57,.26,.10),
    "print400": ("street", "warm", .55,.22,.12),
    "film_grit": ("street", "side", .40,.22,.11),
}


_net_state = threading.local()


def _person_net(model, load):
    # setInput/forward mutate the net. Never share it across threads or forks.
    stat = model.stat()
    key = (os.getpid(), model, stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
    if getattr(_net_state, "key", None) != key:
        _net_state.net = load(str(model))
        _net_state.key = key
    return _net_state.net


def attached(bodies,props):
    """Only keep a prop if it intersects a person or their immediate reach."""
    def near(body,prop):
        x,y,r,b=body
        dx,dy=.06*(r-x),.04*(b-y)
        return x-dx<prop[2] and prop[0]<r+dx and y-dy<prop[3] and prop[1]<b+dy
    return [prop for prop in dict.fromkeys(props) if any(near(b,prop) for b in bodies)]


def companions(size,candidates):
    """Protect groups of visually substantial animals without merging their identities."""
    w,h=size
    return list(dict.fromkeys((l,t,r,b) for confidence,(l,t,r,b) in candidates
                             if confidence>=.62 and (r-l)*(b-t)>=.025*w*h))


def prominent(size,candidates):
    """One large, confident subject. Merge near-identical proposals only."""
    w,h=size
    def area(box):
        l,t,r,b=box
        return (r-l)*(b-t)
    def priority(item):
        confidence,box=item
        l,t,r,b=box
        distance=((l+r)/w-1)**2+((t+b)/h-1)**2
        return confidence*area(box)/(1+distance)
    valid=[item for item in candidates if item[0]>=.62 and area(item[1])>=.08*w*h]
    if not valid:
        return None
    _,primary=max(valid,key=priority)
    x,y,u,v=primary
    same=[primary]
    for _,box in valid:
        l,t,r,b=box
        intersection=max(0,min(u,r)-max(x,l))*max(0,min(v,b)-max(y,t))
        if intersection>=.75*max(area(box),area(primary)):
            same.append(box)
    return tuple(fn(b[i] for b in same) for i,fn in enumerate([min,min,max,max]))


def _checked_detector(path, digest, load):
    """Only pass the bytes that matched the packaged detector's digest."""
    from pathlib import Path
    import hashlib
    blob = Path(path).read_bytes()
    if hashlib.sha256(blob).hexdigest() != digest:
        raise RuntimeError("YOLOX digest mismatch")
    return load(blob)


def _detect_grid(im, net, cv2):
    scale = 640/max(im.size)
    size = tuple(max(1, round(v*scale)) for v in im.size)
    canvas = np.full((640,640,3), 114, np.uint8)
    canvas[:size[1],:size[0]] = np.asarray(im.resize(size))
    try:
        net.setInput(cv2.dnn.blobFromImage(canvas))
        output = net.forward()
        if output.shape != (1, 8400, 85) or not np.isfinite(output).all():
            raise RuntimeError("unexpected YOLOX output")
        result = output[0]
    except cv2.error as exc:
        raise RuntimeError("YOLOX inference failed") from exc
    return result, size


def _box_iou(a, b):
    x,y,r,v = a
    l,t,u,w = b
    common = max(0, min(r,u)-max(x,l))*max(0, min(v,w)-max(y,t))
    return common/max(1., (r-x)*(v-y)+(u-l)*(w-t)-common)


def _plush_conflict(im, box, net, cv2):
    """Verify a spatially coincident toy hypothesis at two subject scales.

    A weak competing label alone must not erase a back, a rider or a
    partially hidden person. Keep ambiguous evidence on inference failure.
    """
    x,y,r,b = box
    try:
        for margin in (.24, .06):
            dx,dy = (r-x)*margin, (b-y)*margin
            region = im.crop((max(0,int(x-dx)), max(0,int(y-dy)),
                              min(im.width,int(np.ceil(r+dx))), min(im.height,int(np.ceil(b+dy)))))
            if margin < .1:
                region = region.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            result,_ = _detect_grid(region,net,cv2)
            if (result[:,4]*result[:,5]).max() >= .5:
                return False
            if margin < .1 and (result[:,4]*result[:,5+77]).max() < .02:
                return False
    except (OSError,RuntimeError,ValueError):
        return False
    return True


def _body_corroborated(im, box):
    """Require an independent whole-person signal for a weak proposal."""
    try:
        from subject_colour import person_mask
        thumb = im.copy()
        thumb.thumbnail((640,640))
        normalized = tuple(c/im.size[i%2] for i,c in enumerate(box))
        return person_mask(thumb, corroborate=normalized)
    except (ImportError, OSError, RuntimeError, ValueError):
        return False


def _occluded_person(im, result, net, cv2):
    """Recheck a missed person when a foreground animal dominates the grid.

    A single reflected, scale-normalized view can separate overlapping
    silhouettes. Use the original proposal floor and require independent
    clothes and anatomy evidence. No face coordinates enter this decision.
    """
    # COCO 14..23. An animal by itself is never a person proposal.
    if not np.any(result[:,4]*result[:,19:29].max(axis=1) >= .50):
        return None
    probe = im.copy()
    probe.thumbnail((512,512), Image.Resampling.LANCZOS)
    try:
        grid,size = _detect_grid(probe.transpose(Image.Transpose.FLIP_LEFT_RIGHT),net,cv2)
    except (OSError,RuntimeError,ValueError):
        return None
    scores = grid[:,4]*grid[:,5]
    idx = int(scores.argmax())
    score = float(scores[idx])
    if score < .10:
        return None
    offset,stride = (0,8) if idx<6400 else ((6400,16) if idx<8000 else (8000,32))
    lo,hi = _bounds(grid[idx:idx+1],np.array([idx-offset]),stride,size)
    a,b = lo[0],hi[0]
    area = float((b-a).prod()/(size[0]*size[1]))
    if area < .025:
        return None
    scale = np.asarray(im.size)/size
    l,t = np.floor(a*scale).astype(int)
    r,v = np.ceil(b*scale).astype(int)
    box = tuple(map(int,(max(0,im.width-r),t,min(im.width,im.width-l),min(im.height,v))))
    if _body_corroborated(im,box):
        return score,area,box
    return None


def person_area(im, *, boxes=None, props=None, objects=None):
    """Largest confident COCO person, relative to unpadded image area."""
    from pathlib import Path
    from native_runtime import opencv
    cv2 = opencv()
    from photo_config import MODELS
    filename, digest = MODELS["bundled_yolox"]
    model = Path(__file__).resolve().parents[1]/"models"/filename
    if not model.is_file():
        raise RuntimeError("YOLOX model missing")
    try:
        # OpenCV's Windows ONNX reader has the same non-ASCII path limitation
        # as MediaPipe.  Cache by the file identity, while loading bytes into
        # the native reader so the skill works from Unicode directories.
        net = _person_net(model, lambda p: _checked_detector(
            p, digest, cv2.dnn.readNetFromONNX))
    except cv2.error as exc:
        raise RuntimeError("YOLOX unavailable") from exc
    result, size = _detect_grid(im,net,cv2)
    proposals, toys = [], []
    weak = None
    scale_xy = np.asarray(im.size)/size
    start, largest = 0, 0.
    accessories=[]
    subjects=[]
    animals=[]
    # Portable objects, animals, vehicles and food. Large structures and
    # furniture often form the background and must not dominate a crop.
    foreground=np.array([*range(1,10),*range(14,30),*range(30,56),63,67,77])+5
    # Bicycle, motorcycle, pets, backpacks, umbrella, bag, tie, case,
    # skis, snowboard, ball, skateboard, surfboard and racket.
    classes=np.array([1,3,15,16,24,25,26,27,28,30,31,32,36,37,38,39,41,67])+5
    for stride in (8,16,32):
        end = start + (640//stride)**2
        layer = result[start:end]
        scores = layer[:,4]*layer[:,5]
        ids = np.flatnonzero(scores > .5)
        if not len(ids) and scores.max() >= .10:
            ids = np.array([int(scores.argmax())])
        if len(ids):
            lo,hi = _bounds(layer[ids],ids,stride,size)
            for idx,a,b in zip(ids,lo,hi):
                area = float((b-a).prod()/(size[0]*size[1]))
                box = tuple(map(int, (*np.floor(a*scale_xy), *np.ceil(b*scale_xy))))
                score = float(scores[idx])
                if score > .5:
                    proposals.append((score,area,box))
                elif area >= .025 and (weak is None or score>weak[0]):
                    weak = (score,area,box)
        # COCO teddy bear (77). Only a competing proposal at the same
        # position can trigger a second look. Never veto a whole image.
        toy = layer[:,4]*layer[:,5+77]
        if toy.max() >= .005:
            i = int(toy.argmax())
            lo,hi = _bounds(layer[i:i+1],np.array([i]),stride,size)
            toys.append(tuple(map(int, (*np.floor(lo[0]*scale_xy), *np.ceil(hi[0]*scale_xy)))))
        if objects is not None:
            confidence=layer[:,4]*layer[:,foreground].max(axis=1)
            ids=np.flatnonzero(confidence>=.62)
            if len(ids):
                lo,hi=_bounds(layer[ids],ids,stride,size)
                factor=np.asarray(im.size)/size
                for idx,a,b in zip(ids,lo,hi):
                    box=tuple(map(int,(*np.floor(a*factor),*np.ceil(b*factor))))
                    proposal=(float(confidence[idx]),box)
                    subjects.append(proposal)
                    if 14<=int(layer[idx,5:].argmax())<=23:
                        animals.append(proposal)
        if props is not None:
            ids=np.flatnonzero(layer[:,4]*layer[:,classes].max(axis=1)>.58)
            if len(ids):
                lo,hi=_bounds(layer[ids],ids,stride,size)
                factor=np.asarray(im.size)/size
                for idx,a,b in zip(ids,lo,hi):
                    score=layer[idx,4]*layer[idx,classes].max()
                    area=(b-a).prod()/(size[0]*size[1])
                    if area>=.002 or (score>.82 and area>=.0006):
                        accessories.append(tuple(map(int,(*np.floor(a*factor),*np.ceil(b*factor)))))
        start = end
    if not proposals and weak is not None:
        _,area,box = weak
        if _body_corroborated(im,box):
            proposals.append(weak)
    if not proposals:
        retry = _occluded_person(im,result,net,cv2)
        if retry is not None:
            proposals.append(retry)
    # Recheck only compact, ambiguous candidates. Keep all original
    # proposals for framing, even if they become object-only locks.
    rejected, checked = [], []
    for score,area,box in sorted(proposals,reverse=True):
        x,y,r,b = box
        if not (.012 <= area <= .52 and .62*(b-y) <= r-x <= 1.6*(b-y)):
            continue
        if (score >= .8 or not any(_box_iou(box,t)>.55 for t in toys)
                or any(_box_iou(box,t)>.5 for t in checked)
                or any(c>=.8 and _box_iou(box,t)>.4 for c,_,t in proposals)):
            continue
        checked.append(box)
        if _plush_conflict(im,box,net,cv2):
            rejected.append(box)
        if len(checked)==3:
            break  # Bound extra inference on dense scenes.
    for score,area,box in proposals:
        if any(_box_iou(box,other)>.45 for other in rejected):
            if props is not None:
                props.append(box)
            continue
        largest = max(largest,area)
        if boxes is not None and (area>=.01 or (area>=.002 and score>.78)):
            boxes.append(box)
    if rejected:
        import sys
        print("object_only=plush_conflict",file=sys.stderr)
    if props is not None:
        props.extend(attached((boxes or [])+list(props),accessories))
    if objects is not None and not boxes:
        primary=prominent(im.size,subjects)
        if primary:
            objects.append(primary)
        objects.extend(box for box in companions(im.size,animals) if box!=primary)
    return largest


def _bounds(people, indices, stride, size):
    """Decode YOLOX grid coordinates and exclude letterbox padding."""
    grid = 640 // stride
    cells = np.column_stack((indices % grid, indices // grid))
    centers = (people[:, :2] + cells) * stride
    half = np.exp(np.clip(people[:, 2:4], -16, 16)) * (stride / 2)
    return np.clip(centers-half, 0, size), np.clip(centers+half, 0, size)


def _visible_area(people, indices, stride, size):
    lo,hi = _bounds(people,indices,stride,size)
    extent = hi-lo
    return float(extent.prod(axis=1).max() / (size[0]*size[1]))


def _low_key_lights(y, person):
    """Small bright clusters in a dark environment, not an entire sky."""
    if person > .19 or y.mean() > .305 or (y < .26).mean() < .56:
        return False
    lights = y > .76
    if not .001 <= lights.mean() <= .052:
        return False
    # Require support across adjacent pixels and dark surrounding zones.
    support = (lights[1:,:]&lights[:-1,:]).sum() + (lights[:,1:]&lights[:,:-1]).sum()
    if support < .50*lights.sum():
        return False
    patches = y.reshape(9,10,12,10).transpose(0,2,1,3)
    return bool(((patches.max((2,3)) > .76)&(patches.mean((2,3)) < .40)).sum() >= 2)


def _practical_fit(y, r, b, person):
    """Affinity for small warm practicals rather than a luminous sky.

    A large bright swath, saturated flood or an almost black frame is
    weak evidence. A small figure can support the story, never create it.
    """
    hot=y>.76
    if not hot.any():
        return 0.
    warmth = float(np.median((r-b)[hot]))
    lift = float(np.clip((warmth+.03)/.20,0.,1.))
    spread = float(np.clip((.235-(y>.45).mean())/.13,0.,1.))
    room = float(np.clip((y.mean()-.045)/.055,0.,1.))
    return lift*spread*room*(.72+.28*float(np.clip(person/.045,0.,1.)))


def rank(im, *, subject_mask=None, selection=None, evidence=None, quiet=False, face_hints=()):
    from colour_balance import find_faces, with_hints
    thumb = im.copy() if max(im.size) <= 640 else im.resize(
        tuple(max(1, round(v*640/max(im.size))) for v in im.size), Image.Resampling.LANCZOS)
    try:
        faces = find_faces(thumb)
        detector = "yunet"
    except Exception:
        faces, detector = [], "pixels"
    bodies=[]
    try:
        person = person_area(thumb,boxes=bodies if evidence is not None or face_hints else None)
        detector = "yolox+yunet" if detector == "yunet" else "yolox"
    except (ImportError, OSError, RuntimeError):
        person = 0.
        bodies.clear()
    # Keep all composition proposals for colour and crop safety. An object
    # can resemble a face to a single detector. Require support at the
    # same location before an additional proposal changes scene priority.
    scene_faces=list(faces)
    if face_hints:
        faces=with_hints(faces,face_hints,thumb.size)
        for box in faces[len(scene_faces):]:
            l,t,r,b=box
            cx,cy=(l+r)*.5,(t+b)*.5
            if any(x<=cx<u and y<=cy<v for x,y,u,v in bodies):
                scene_faces.append(box)
    face = any((r-l)*(b-t) > .002*thumb.width*thumb.height for l,t,r,b in scene_faces)
    rgb = np.asarray(thumb.resize((120,90)), dtype=float)/255
    r,g,b = rgb.transpose(2,0,1)
    y = .213*r+.715*g+.072*b
    spread = np.ptp(rgb, axis=2)
    mean, std, sat = y.mean(), y.std(), spread.mean()
    center = np.s_[18:72,30:90]
    key = y >= np.percentile(y, 75)
    warmth = (r-b)[key].mean()
    skin = (r>g+.035)&(r<g+.31)&(g>b+.015)&(y>.23)&(y<.91)
    sky = ((b>r+.09)&(b>g+.025)&(y>.27))[:45].mean()
    grass = ((g>b+.045)&(g>r-.018)&(y>.13))[30:].mean()
    amber = ((r>b+.16)&(r>g+.05)&(y>.31))[:55].mean()
    side = abs(y[:,:40].mean()-y[:,80:].mean())
    delta = y[center].mean()-mean
    dark = (y<.24).mean()
    colored = ((spread>.34)&(y>.14)).mean()
    magenta = ((b>g+.09)&(r>g+.05)).mean()
    edge = np.abs(np.diff(y)).mean()
    # Smooth pink/blue skies can have the same hue mix as LED lighting.
    twilight = sky>.24 and edge<.021 and mean<.42 and (magenta>.04 or dark>.38)
    lamps = mean<.39 and dark>.28 and (magenta>.028 or (colored>.055 and
            (spread>.52).mean()>.017 and edge>.032))
    night = mean < .27 or (dark>.59 and mean<.34) or lamps
    window = dark>.45 and sky>.08 and y.reshape(3,30,4,30).mean((1,3)).max()>.56
    # Contiguous warm horizon rather than scattered incandescent highlights.
    upper = y[:45]
    smooth = np.abs(np.diff(upper)).mean()
    # Require sustained warmth so a thin sign or railing cannot trigger dusk.
    rows = (r-b)[:60].mean(1)
    horizon = np.median(np.lib.stride_tricks.sliding_window_view(rows, 5), axis=1).max()
    # A cool upper sky gives a muted warm horizon stronger relative contrast.
    threshold = .15 if np.median(rows[:12]) < -.10 else .175
    # A skyline between buildings may only be smooth across a part of each row.
    framed = False
    if smooth < .043 and horizon > threshold and amber > .105:
        bright = (upper > .55) & ((r-b)[:45] > .16)
        windows = np.lib.stride_tricks.sliding_window_view(bright, (5, 32))
        framed = windows.all(axis=(2, 3)).any()
    sunset = (not night and sky<.34 and smooth<.043 and (upper.std(1).min()<.065 or framed)
              and (horizon>threshold or (amber>.105 and warmth>.105)))
    # Under a common illuminant, even the lower rows share the same
    # colour bias. A distinct warm band or cool sky still supports dusk.
    if sunset and std > .035 and sky < .05:
        floor = np.median((r-b)[60:].mean(1))
        common = min(np.median(rows[:30]), np.median(rows[30:]), floor)
        if common > .12 and horizon < 2*common:
            sunset = False
    # A person box alone can cover a silhouette against open sky or
    # furnishings under tungsten light. Keep confirmed faces independent.
    environment = (sky>.38 and skin.mean()<.035) or (
        skin.mean()>.32 and .5*skin.mean()<skin[center].mean()<1.15*skin.mean() and std>.16)
    # A small warm opening below a cool sky can be hidden by a large foreground.
    dawn = False
    if sky > .22 and smooth < .035 and mean < .44 and not lamps:
        band = ((r-b > .12) & (y > .55))[:45]
        dawn = np.lib.stride_tricks.sliding_window_view(band, (4,16)).mean((2,3)).max() >= .85
    # A large person box may be the photographer's legs or equipment.
    environment |= mean > .55 and grass > .25 and skin.mean() < .10
    # Colour separation can provide weak foreground evidence regardless of
    # where it appears. Do not require a sky, grass, or a particular location.
    warm_mass=skin.reshape(3,30,4,30).mean((1,3))
    cool_mass=((b-r>.09)&(y>.18)).reshape(3,30,4,30).mean((1,3))
    # Horizontally uniform warm ground below a blue sky is not a figure.
    lateral=np.ptp(warm_mass.mean(axis=0))
    colour_planes=(lateral>.20 and warm_mass.max()>.60 and cool_mass.max()>.60
                   and skin.mean()>.20 and warmth<0 and std>.14)
    if colour_planes:
        environment=False
    subject = person>.22 and mean>.14 and not lamps and not environment
    # Warm walls and sand can dominate the colour of a cooler central figure.
    def prominence(field):
        middle = field[18:72]
        return middle[:,40:-40].mean() - .5*(middle[:,:30].mean()+middle[:,-30:].mean())

    relief = prominence(np.abs(np.diff(y)))
    warm_gap = prominence(skin)
    isolated = warm_gap < -.34 and prominence(spread) < -.045 and std > .16
    skin_hint = detector == "pixels" and not night and (
        colour_planes or (skin[center].mean()>.19 and skin.mean()<.15 and sat>.075)
        or (warm_gap>.09 and relief>.009 and std>.23 and grass>.12)
        or (sky>.40 and relief>.011 and skin.mean()>.025 and mean<.42)
        or (warm_gap>.16 and relief>.012 and sky>.10 and std>.23)
        or (relief>.03 and warm_gap>.10 and prominence(y<.22)>.08 and std>.24)
        or (sat<.025 and std>.17 and prominence(y<.22)>.06 and smooth<.013))
    if detector=="pixels" and night and not lamps and warm_gap>.28 and prominence(y>.66)>.32:
        subject = True
    # Mixed skylines can hide a continuous warm band behind towers or swings.
    cool_top = rows[:12].mean() < -.035
    if cool_top and not night and smooth < .035 and horizon>.155 and amber>.06:
        if sky>.35:
            dawn = True
        elif grass<.10 and warmth>.08:
            sunset = True
    # A dark centre alone is not backlight: require a bright surrounding field.
    # Use light levels, not the colour of the surrounding material.
    surround=np.ones(y.shape,dtype=bool)
    surround[center]=False
    diffuse=delta<-.105 and std>.205 and np.percentile(y[surround],95)<.78
    # Low mean chroma can hide a small vivid subject. Require spatial support
    # so isolated chromatic noise cannot veto a quiet monochrome treatment.
    blocks=spread.reshape(9,10,12,10).mean((1,3))
    accent=blocks.max()>.25 and sat<.052
    neutral=spread.max()==0 or (sat<.012 and blocks.max()<.025 and not night)
    if detector=="pixels" and sat<.052 and not neutral:
        # A small patch of actual warm colour in a nearly monochrome
        # scene can be a person. Keep colour as an automatic alternative,
        # without registering a synthetic face or changing a manual look.
        flesh = (r-g>.026) & (r-b>.048) & (g-b>-.033) & (g-b<.17)
        flesh &= (y>.12) & (y<.95) & (spread<.48)
        skin_blocks = flesh.reshape(9,10,12,10).mean((1,3))
        if flesh.mean()>.007 and skin_blocks.max()>.34:
            accent=True
    if neutral:
        scene="gray"
    elif (face and mean>.14) or (isolated and not night) or ((subject or skin_hint) and not (sunset or dawn)):
        scene = "portrait"
    elif sunset:
        scene = "sunset" if mean>.39 or amber>.22 or (horizon>.20 and std>.24) else "dusk"
    elif twilight or dawn:
        scene = "dusk"
    elif window:
        scene = "backlit"
    elif night:
        scene = "night"
    elif sat<.052 and side>.125 and delta<-.07:
        scene = "backlit"
    elif .035 < sat < .052 and grass > .08 and (y>.8).mean() > .04:
        scene = "land"
    elif sat<.052 and not accent:
        scene = "gray"
    elif diffuse:
        scene = "street"
    elif delta<-.105 and std>.205:
        scene = "backlit"
    elif grass>.115 or (sky>.22 and smooth<.06) or (mean>.55 and edge<.025 and (b>r+.035)[45:].mean()>.26):
        scene = "land"
    elif mean<.41 and warmth<-.065 and edge<.04:
        scene = "dusk"
    else:
        scene = "street"
    if scene=="night" and (lamps or colored>.04):
        light = "color"
    elif (scene=="night" and abs(warmth)<.065) or (scene=="portrait" and night):
        light = "spot"
    elif scene=="backlit" and (window or std<.31):
        light = "back"
    elif scene=="portrait":
        light = "side" if side>.11 or std>.23 else "soft"
    elif twilight or (dawn and scene=="dusk"):
        light = "cool"
    elif diffuse and scene=="street":
        light = "soft"
    elif warmth>.105:
        light = "warm"
    elif warmth<-.09 and (scene!="land" or std<.21):
        light = "cool"
    elif side>.125:
        light = "side"
    elif std>.205:
        light = "hard"
    elif colored>.29:
        light = "color"
    else:
        light = "soft"
    scores = {}
    for name,(subject,key_light,m,c,s) in PROFILES.items():
        penalty = 45*(subject!=scene)+12*(key_light!=light)
        # The hard clip starts near input 0.214. Discount only when much
        # of the photo would lose information that is still present.
        if name == "hicontrast" and scene == "gray":
            penalty += min(16., 80*max(0., ((y>.02) & (y<.214)).mean()-.10))
        scores[name] = max(0.,100-penalty-32*abs(mean-m)-55*abs(std-c)-42*abs(sat-s))
    story = scene in ("night","street","portrait","backlit") and _low_key_lights(y,person)
    if story:
        # Compete in trials, never override scene classification, the winning
        # profile, an explicit recipe, or a subject-colour mask.
        floor = sorted(scores.values(),reverse=True)[3]
        ceiling = max(scores.values())-.5
        affinity = _practical_fit(y,r,b,person)
        for key,offset in (("film_grit",.28),("negative",.12)):
            base = min(ceiling,floor+offset)
            weight = affinity if key=="film_grit" else .48*affinity
            scores[key] = max(scores[key],base+weight*(ceiling-base))
    ordered = dict(sorted(scores.items(), key=lambda item:-item[1]))
    if (selection is not None and subject_mask is None and scene=="portrait"
            and light!="spot" and (face or person>.22) and sat>.05):
        import subject_colour
        try:
            candidate = subject_colour.load_mask(im,"auto")
        except ValueError:
            candidate = None
        if candidate is not None and subject_colour.colour_contrast(im,candidate):
            selection["mask"] = subject_mask = candidate
    if subject_mask is not None:
        from subject_colour import validate_mask
        validate_mask(subject_mask,im.size)
        # A colour mask is explicit creative intent, independent of depth masks.
        ordered = {"selective":100., **ordered}
    if evidence is not None:
        def project(boxes):
            return [tuple(c*im.size[i%2]/thumb.size[i%2] for i,c in enumerate(box))
                    for box in boxes]
        evidence.update(scene=scene,light=light,detector=detector,low_key_lights=story,
                        faces=project(faces),bodies=project(bodies),
                        scene_faces=project(scene_faces))
    if quiet:
        return ordered
    print(f"scene={scene} light={light} detector={detector} face={int(face)} person={person:.3f} "
          f"mean={mean:.3f} contrast={std:.3f} chroma={sat:.3f} "
          "top3="+",".join(f"{k}:{ordered[k]:.2f}" for k in list(ordered)[:3]))
    return ordered
