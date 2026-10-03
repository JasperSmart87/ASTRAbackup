"""Find recent motion inside captured window pixels. Never changes the target."""
import numpy as np
from PIL import Image


class MotionDetail:
    def __init__(self):
        self.previous = None
        self.activity = None

    def update(self, rgb):
        thumb = Image.fromarray(rgb).convert('L')
        thumb.thumbnail((192,192))
        current = np.asarray(thumb, dtype=np.int16)
        if self.previous is None or self.previous.shape != current.shape:
            self.activity = np.zeros(current.shape, dtype=np.float32)
        else:
            self.activity *= .94
            self.activity += (np.abs(current-self.previous) > 20).astype(np.float32)
        self.previous = current

    def box(self, rgb):
        if self.activity is None:
            return None
        from scipy.ndimage import binary_dilation, label, find_objects
        moving = self.activity > .8
        if moving.sum() < 12:
            return None
        labels, count = label(binary_dilation(moving, iterations=3))
        sizes = np.bincount(labels.ravel()); sizes[0] = 0
        if not count:
            return None
        region = find_objects(labels)[int(sizes.argmax())-1]
        y, x = region
        h,w = moving.shape
        # A broad change (page scroll, resize, scene filling the window) is
        # already represented by the full frame. Avoid redundant detail crops.
        if (y.stop-y.start)*(x.stop-x.start) > .65*w*h:
            return None
        pad_x=max(4, int((x.stop-x.start)*.25))
        pad_y=max(4, int((y.stop-y.start)*.25))
        height,width=rgb.shape[:2]
        box = (max(0,x.start-pad_x)*width//w, max(0,y.start-pad_y)*height//h,
               min(w,x.stop+pad_x)*width//w, min(h,y.stop+pad_y)*height//h)
        if (box[2]-box[0])*(box[3]-box[1]) > .8*width*height:
            return None
        return box
