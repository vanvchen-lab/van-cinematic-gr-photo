"""Gaze, leading room, eye height and attached props remain subordinate to hard boxes."""
if not __debug__:
    raise SystemExit('optimized Python disables assertions')
from PIL import Image
import vision, matching
im=Image.new("RGB",(600,400),"gray")
face=(266,112,334,180)
left=vision.choose(im,.75,[face],faces=[face],direction="left")
right=vision.choose(im,.75,[face],faces=[face],direction="right")
assert right[0]>left[0]+55 and left[0]<=266 and right[2]>=334
assert vision.choose(im,.75,[face,(405,0,480,40)],faces=[face],direction="left")[2]>=480
vert=vision.choose(im,2,[face],faces=[face])
assert .26< (140-vert[1])/300 <.43
assert vision.head_turn((10,20),(40,20),(33,34))=='right'
assert vision.head_turn((10,20),(40,20),(24,34)) is None
assert vision.head_turn((10,20),(11,26),(33,34)) is None
props=[(40,20,130,120),(320,100,529,224),(330,150,380,280)]
assert matching.attached([face],props)==props[1:]
assert matching.attached([],props)==[]
print("direction PASS")
