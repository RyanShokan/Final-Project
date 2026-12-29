"""The horse icon each user chose.

The choices are kept outside the database, in user_icons.json: a dictionary from the user's ID
to the image of the horse, such as {"300000001": "show-jumping.webp"}.
"""

import json
import os
import threading
from pathlib import Path

# The images are in static/images/horses.
HORSES = {
    "show-jumping.webp": "Black horse",
    "seat-balance.webp": "Spotted horse",
    "canter-gallop.webp": "Gray horse",
    "dressage-basics.webp": "Golden horse",
    "cross-country.webp": "Chestnut horse",
    "advanced-jumping.webp": "Bay horse",
    "trail-ride.webp": "Dark brown horse",
}

_save_lock = threading.Lock()


def resolve_icons_file(instance_path):
    """On Azure the file sits next to the old SQLite file, in a folder that deployments keep."""
    sqlite_path = os.environ.get("FITTAU_DATABASE")
    folder = Path(sqlite_path).parent if sqlite_path else Path(instance_path)
    return folder / "user_icons.json"


def load_icons(icons_file):
    try:
        return json.loads(Path(icons_file).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def get_icon(icons_file, user_id):
    """The image the user chose, or None if they have not chosen one of the horses."""
    try:
        image = load_icons(icons_file).get(str(user_id))
    except ValueError:
        # A damaged file should cost users their icon, not the whole page.
        return None
    return image if image in HORSES else None


def save_icon(icons_file, user_id, image):
    icons_file = Path(icons_file)
    with _save_lock:
        icons = load_icons(icons_file)
        icons[str(user_id)] = image
        icons_file.parent.mkdir(parents=True, exist_ok=True)
        # Write a full copy first, so a crash cannot leave a half-written file.
        new_file = icons_file.with_suffix(".tmp")
        new_file.write_text(json.dumps(icons, indent=2), encoding="utf-8")
        os.replace(new_file, icons_file)
