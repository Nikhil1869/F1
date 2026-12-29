"""Runtime protection for unused APIs in transitive dependencies."""

import sys

IMAGE_MATH_MODULES = ("PIL.ImageMath", "PIL._imagingmath")


def block_unused_image_math():
    """Keep Pillow's image expression API out of the Flask process."""
    for name in IMAGE_MATH_MODULES:
        if sys.modules.get(name) is not None:
            raise RuntimeError(
                f"{name} was imported before the runtime protection was installed."
            )
    # An entry of None makes the standard Python importer reject this module.
    # Other Pillow modules used by plotting dependencies are unaffected.
    for name in IMAGE_MATH_MODULES:
        sys.modules[name] = None
