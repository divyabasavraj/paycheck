"""Cheap image checks run before any model sees a screenshot.

On Day 2 every model tested (4 vendors) read a blurry screenshot and confidently
invented a full statement. Asking the model "can you read this?" doesn't work, so the
guard is plain code: a sharpness score, measured before the model is called.
"""

from io import BytesIO

from PIL import Image, ImageFilter, ImageStat, UnidentifiedImageError

WIDTH = 720  # score at a fixed width so phone resolution doesn't change it
MIN_WIDTH = 300
# Variance of the Laplacian (an edge detector). Sharp text has strong edges.
# Mock screens score 439–568, the blurry one 42 (see docs/PROJECT_LOG.md, Day 3).
MIN_SHARPNESS = 100

_LAPLACIAN = ImageFilter.Kernel((3, 3), [0, 1, 0, 1, -4, 1, 0, 1, 0], scale=1, offset=128)


def sharpness(image: Image.Image) -> float:
    gray = image.convert("L")
    gray = gray.resize((WIDTH, max(1, round(gray.height * WIDTH / gray.width))))
    return ImageStat.Stat(gray.filter(_LAPLACIAN)).var[0]


def quality_problem(data: bytes) -> str | None:
    """Why this image can't be read reliably, or None if it looks fine."""
    try:
        image = Image.open(BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError):
        return "This isn't an image file I can open."
    if image.width < MIN_WIDTH:
        return f"The image is too small ({image.width}px wide) to read the numbers."
    if sharpness(image) < MIN_SHARPNESS:
        return "The image is too blurry to read the numbers reliably."
    return None
