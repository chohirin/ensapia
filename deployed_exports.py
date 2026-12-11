"""Commit complete, verified Unity exports and consume them in timestamp order."""

import base64
import hashlib
import io
import json
import re
import shutil
from datetime import datetime, timedelta, timezone

from PIL import Image

from figma_watch import connection
from unity_transfer import slots
from unity_watch import UnityWatch, prepare_samples


class OldExport(ValueError):
    pass


def validate(payload, item_id):
    doc = json.loads(payload)
    manifest, images = doc["manifest"], doc["images"]
    if manifest["format"] != 1 or len(manifest["items"]) != 1:
        raise ValueError("invalid manifest")
    at = datetime.fromisoformat(manifest["exported_at"])
    if at.tzinfo is None or at > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise ValueError("invalid export timestamp")
    item = manifest["items"][0]
    if item["item_id"] != item_id or sorted(s["slot"] for s in item["surfaces"]) != sorted(slots):
        raise ValueError("invalid item or slots")
    blobs = {}
    entries = []
    for surface in sorted(item["surfaces"], key=lambda s: s["slot"]):
        slot = surface["slot"]
        if surface.get("error"):
            entries.append({"slot": slot, "error": "Unity에서 이 위치의 그림을 내보내지 못했습니다."})
            continue
        raw = base64.b64decode(images[slot], validate=True)
        digest = hashlib.sha256(raw).hexdigest()
        if digest != surface["sha256"]:
            raise ValueError("image hash mismatch")
        with Image.open(io.BytesIO(raw)) as picture:
            if picture.format != "PNG" or max(picture.size) > 2048:
                raise ValueError("expected a thumbnail PNG")
            picture.verify()
        asset = surface["asset_path"]
        if not isinstance(asset, str) or not asset.startswith("Assets/") or len(asset) > 300 or not asset.isprintable():
            raise ValueError("invalid Unity asset")
        tint = surface.get("tint", "")
        if tint and not re.fullmatch(r"#[a-fA-F0-9]{6,8}", tint):
            raise ValueError("invalid tint")
        name = "images/" + digest + ".png"
        blobs[name] = raw
        entries.append(dict(slot=slot, sha256=digest, image=name, asset_path=asset, tint=tint))
    if set(images) != {e["slot"] for e in entries if "image" in e}:
        raise ValueError("unexpected image")
    return {"format": 1, "exported_at": at.isoformat(), "items": [{"item_id": item_id, "surfaces": entries}]}, blobs


class RemoteExports:
    def __init__(self, directory, watch):
        self.watch = watch
        self.directory = directory
        self.original = directory / "samples"
        self.live = directory / "unity-samples"
        self.unity = UnityWatch(directory, self.live, watch.change["item"]["id"])
        self.manifest = self.unity.export / "manifest.json"
        (self.unity.export / "images").mkdir(parents=True, exist_ok=True)

    def apply(self):
        if not self.manifest.exists():
            return False
        if self.watch.unity_watch is None:
            prepare_samples(self.original, self.live)
            shutil.copytree(self.original / "approved-cache", self.live / "approved-cache", dirs_exist_ok=True)
            self.watch.mock_dir = self.live
            self.watch.unity_watch = self.unity
        if self.unity.check():
            # A crash can occur between the inspection commit and marking the export consumed.
            with connection(self.watch.database) as db:
                row = db.execute("SELECT handoff FROM reports ORDER BY id DESC LIMIT 1").fetchone()
            last = (json.loads(row[0]).get("unity") or {}) if row else {}
            if last.get("surfaces") != self.unity.latest()["surfaces"]:
                if not self.watch.observation_changed():
                    raise RuntimeError("approval unavailable")
            self.unity.mark_inspected()
        return True

    def accept(self, payload):
        manifest, blobs = validate(payload, self.unity.item_id)
        if self.manifest.exists():
            old = json.loads(self.manifest.read_text())
            self.apply()
            if old == manifest:
                return
            if datetime.fromisoformat(manifest["exported_at"]) <= datetime.fromisoformat(old["exported_at"]):
                raise OldExport("stale or ambiguous export time")
        for name, raw in blobs.items():
            path = self.unity.export / name
            if not path.exists():
                temp = path.with_suffix(".tmp")
                temp.write_bytes(raw)
                temp.replace(path)
        temp = self.manifest.with_suffix(".tmp")
        temp.write_text(json.dumps(manifest))
        temp.replace(self.manifest)
        self.apply()
