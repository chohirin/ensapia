"""Commit complete, verified Unity exports and consume them in timestamp order."""

import base64
import hashlib
import io
import json
import re
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone

from PIL import Image

from tracky.figma_watch import connection
from tracky.figma_client import FigmaError
from tracky_status import record_issue
from unity_transfer import slots
from unity_watch import UnityWatch, prepare_samples


class OldExport(ValueError):
    pass


class InvalidExport(ValueError):
    pass


class InspectionFailed(RuntimeError):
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
    result = {"format": 1, "exported_at": at.isoformat(), "items": [{"item_id": item_id, "surfaces": entries}]}
    if "catalog" in doc:
        catalog = doc["catalog"]
        if not isinstance(catalog, list) or not 0 < len(catalog) <= 10000:
            raise ValueError("invalid Unity catalog")
        ids, names = set(), set()
        for row in catalog:
            if (set(row) != {"item_id", "name", "rarity", "price"}
                    or not all(isinstance(row[k], str) and row[k].strip() for k in ("item_id", "name", "rarity"))
                    or type(row["price"]) is not int or row["price"] < 0):
                raise ValueError("invalid Unity item")
            name = "".join(row["name"].split())
            if row["item_id"] in ids or name in names:
                raise ValueError("duplicate Unity item")
            ids.add(row["item_id"])
            names.add(name)
        if item_id not in ids:
            raise ValueError("missing Unity item")
        result["catalog"] = catalog
    return result, blobs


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
        try:
            self.inspect_manifest()
        except (FigmaError, OSError, ValueError, RuntimeError, KeyError, TypeError, sqlite3.Error) as exc:
            record_issue(self.watch.database, "이미지 검수", str(exc))
            raise InspectionFailed("이미지 검수 실패") from exc
        record_issue(self.watch.database, "이미지 검수")
        return True

    def prepare(self):
        prepare_samples(self.original, self.live)
        if (self.original / "approved-cache").is_dir():
            shutil.copytree(self.original / "approved-cache", self.live / "approved-cache", dirs_exist_ok=True)
        self.watch.mock_dir = self.live
        self.watch.unity_watch = self.unity

    def inspect_manifest(self):
        if self.watch.unity_watch is None:
            self.prepare()
        changed = self.unity.check()
        current = self.unity.latest()
        # A new save gets a real comparison even when its pixels are unchanged.
        # A retry after committing the report must reuse that comparison.
        with connection(self.watch.database) as db:
            row = db.execute("SELECT handoff FROM reports WHERE id > ? ORDER BY id DESC LIMIT 1",
                             (self.watch.deployment_floor or 0,)).fetchone()
        if self.watch.deployment_floor is not None and row is None:
            # Keep the saved images ready for the first new approval, without inspecting a historical version.
            return
        last = (json.loads(row[0]).get("unity") or {}) if row else {}
        if any(last.get(key) != current[key] for key in ("exported_at", "surfaces")):
            if not self.watch.observation_changed():
                raise RuntimeError("검수에 사용할 Figma 승인 기준이 없습니다")
        if changed:
            self.unity.mark_inspected()

    def accept(self, payload):
        try:
            manifest, blobs = validate(payload, self.unity.item_id)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError, OSError,
                SyntaxError, Image.DecompressionBombError) as exc:
            reason = str(exc) if type(exc) is ValueError and str(exc) in {
                "invalid manifest", "invalid export timestamp", "invalid item or slots", "image hash mismatch",
                "expected a thumbnail PNG", "invalid Unity asset", "invalid tint", "unexpected image"
            } else "필수 필드, 날짜 또는 PNG 형식이 올바르지 않습니다"
            raise InvalidExport(reason) from exc
        if self.manifest.exists():
            old = json.loads(self.manifest.read_text())
            self.apply()
            same_images = all(old[key] == manifest[key] for key in ("format", "exported_at", "items"))
            if old == manifest or (same_images and "catalog" not in manifest):
                return
            enrich = same_images and "catalog" not in old
            if not enrich and datetime.fromisoformat(manifest["exported_at"]) <= datetime.fromisoformat(old["exported_at"]):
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
