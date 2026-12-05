"""Local-only raster photo validation; preserve originals, strip preview metadata."""
import hashlib
from io import BytesIO
import warnings
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_PHOTO_PIXELS = 25_000_000
FORMATS = {'JPEG': 'image/jpeg', 'PNG': 'image/png', 'WEBP': 'image/webp'}


def prepare_photo(data):
    if not data or len(data) > MAX_PHOTO_BYTES:
        raise ValueError('Photo must be nonempty and at most 10 MiB')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as image:
                if image.format not in FORMATS:
                    raise ValueError('Only JPEG, PNG and WebP photos are supported')
                width, height = image.size
                if width * height > MAX_PHOTO_PIXELS:
                    raise ValueError('Photo exceeds 25 megapixels')
                mime = FORMATS[image.format]
                if getattr(image, 'n_frames', 1) != 1:
                    raise ValueError('Animated images are not supported')
                image.verify()
            with Image.open(BytesIO(data)) as image:
                image = ImageOps.exif_transpose(image)
                image.thumbnail((1200, 1200))
                # New pixel-only image: never carry EXIF, GPS, ICC or textual metadata.
                rgb = image.convert('RGBA')
                clean = Image.new('RGB', rgb.size, 'white')
                clean.paste(rgb, mask=rgb.getchannel('A'))
                preview = BytesIO()
                clean.save(preview, format='JPEG', quality=85)
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError,
            Image.DecompressionBombWarning) as exc:
        raise ValueError('Invalid or unsafe raster photo') from exc
    return {'sha256': hashlib.sha256(data).hexdigest(), 'mime_type': mime,
            'byte_size': len(data), 'width': width, 'height': height,
            'original': data, 'preview': preview.getvalue()}
