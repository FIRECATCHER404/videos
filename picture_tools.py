"""Image support shared by channel art and post attachments."""
import io
import sys
from pathlib import Path


def picture_problem():
    """Check only the Pillow components used by MyTube, in the running Python."""
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    try:
        import tkinter as tk
    except (ImportError, OSError) as exc:
        return f"Python at {python} could not load Tk.\n\n{exc}"
    if tk.TkVersion < 8.6:
        return f"Python at {python} uses Tk {tk.TkVersion}. Picture previews need Tk 8.6 or later."
    try:
        from PIL import Image, ImageDraw, ImageOps, features
    except (ImportError, OSError) as exc:
        if isinstance(exc, ModuleNotFoundError) and exc.name == "PIL":
            return (f"Pillow is missing from {python}.\n\n"
                    "Run python -m pip install Pillow with this interpreter or use the virtual environment in the README.")
        return f"Python at {python} could not load Pillow.\n\n{exc}"
    if not hasattr(Image, "Resampling"):
        return f"The Pillow version used by {python} is too old. Install Pillow 9.1 or later."
    for codec, label in (("webp", "WebP"), ("zlib", "PNG")):
        if not features.check(codec):
            return (f"Pillow at {Image.__file__} lacks {label} support.\n\n"
                    "Follow the virtual environment steps in the README to use a full Pillow build.")
    return None


def preview_photo(image, master):
    """Use native Tk 8.6 PNG support even where Pillow's Tk extension is absent."""
    import tkinter as tk
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", compress_level=1)
    return tk.PhotoImage(master=master, data=buffer.getvalue(), format="png")


if __name__ == "__main__":
    problem = picture_problem()
    if problem:
        raise SystemExit(problem)
    import PIL
    import tkinter as tk
    print(f"Python {sys.executable}\nPillow {PIL.__version__} at {PIL.__file__}\n"
          f"Tk {tk.TkVersion}, PNG and WebP available.")
