"""Private, validated raster profile images (new uploads only)."""
import io
import os
import re
import uuid
from pathlib import Path
from flask import current_app, url_for
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_DIMENSION = 2048
PRIVATE_NAME = re.compile(r'private_[0-9a-f]{32}\.jpg\Z')


def is_private_image(name):
    return bool(name and PRIVATE_NAME.fullmatch(name))


def image_directory():
    directory = Path(current_app.instance_path) / 'private-profile-images'
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    return directory


def save_profile_image(file):
    """Return a random basename; never trust the upload's filename or MIME."""
    data = file.stream.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError('Profile image must be 5 MB or smaller.')
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in {'JPEG', 'PNG'}:
                raise ValueError('Only JPEG and PNG images are supported.')
            if not (0 < image.width <= MAX_DIMENSION and
                    0 < image.height <= MAX_DIMENSION):
                raise ValueError('Image dimensions must not exceed 2048 x 2048.')
            if getattr(image, 'n_frames', 1) != 1:
                raise ValueError('Animated images are not supported.')
            image.verify()
        # Decode, orient and re-encode the pixels. Original metadata and
        # trailing bytes are not preserved.
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            pixels = ImageOps.exif_transpose(image).convert('RGB')
            clean = Image.new('RGB', pixels.size)
            clean.paste(pixels)
            encoded = io.BytesIO()
            clean.save(encoded, format='JPEG', quality=85)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError,
            Image.DecompressionBombWarning, SyntaxError) as exc:
        raise ValueError('Invalid profile image.') from exc
    name = f'private_{uuid.uuid4().hex}.jpg'
    path = image_directory() / name
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as output:
            output.write(encoded.getvalue())
    except FileExistsError:
        # Do not remove another upload if a name collision occurs.
        raise
    except OSError:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            current_app.logger.warning('Unable to remove incomplete profile image.')
        raise
    return name


def discard_new_image(name):
    """Clean up only a freshly generated file when registration rolls back."""
    if is_private_image(name):
        try:
            (image_directory() / name).unlink(missing_ok=True)
        except OSError:
            current_app.logger.warning('Unable to remove failed registration image.')


def private_image_url(user):
    if is_private_image(user.profile_image):
        return url_for('auth.profile_image', user_id=user.id)
    return None
