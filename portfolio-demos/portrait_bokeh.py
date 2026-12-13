"""Natural "portrait mode" for an avatar photo: the person stays sharp, the background gets a soft camera blur.
The background is blurred without the person in it (normalised masked blur), so there is no halo around the hair."""
import sys

import numpy as np
from PIL import Image, ImageFilter
from rembg import new_session, remove

source, target = sys.argv[1], sys.argv[2]
radius = float(sys.argv[3]) if len(sys.argv) > 3 else 14

image = Image.open(source).convert("RGB")
cutout = remove(image, session=new_session("u2net_human_seg"), only_mask=True)
mask = np.asarray(cutout.filter(ImageFilter.GaussianBlur(1.2)), dtype=np.float32) / 255.0  # 1 = person

pixels = np.asarray(image, dtype=np.float32)
background_weight = (1.0 - mask)[..., None]


def blur(array, blur_radius):
    from scipy.ndimage import gaussian_filter
    return gaussian_filter(array, sigma=(blur_radius, blur_radius, 0))


# Masked blur: average only background pixels, so the person's colours don't bleed into the blurred background.
weighted = blur(pixels * background_weight, radius)
weights = blur(np.repeat(background_weight, 3, axis=-1), radius)
blurred_background = weighted / np.maximum(weights, 1e-3)
# Where the person covered everything nearby, fall back to a wider blur of the whole image.
wide = blur(pixels, radius * 3)
blurred_background = np.where(weights > 0.05, blurred_background, wide)
# A touch softer and less contrasty, like real out-of-focus light.
blurred_background = blurred_background * 0.97 + 255 * 0.015

person = mask[..., None]
result = pixels * person + blurred_background * (1 - person)
Image.fromarray(np.clip(result, 0, 255).astype(np.uint8)).save(target, quality=94)
print("saved", target, "person share %.0f%%" % (mask.mean() * 100))
