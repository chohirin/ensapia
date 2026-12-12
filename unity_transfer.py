"""Send a complete Unity shop export to the review service when the manifest changes."""

import argparse
import base64
import hashlib
import json
import os
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from tracky.tracky_env import load_env

slots = ("shop-list", "shop-detail")
max_payload = 12 * 1024 * 1024


def pack(export, item_id):
    path = export / "manifest.json"
    original = path.read_bytes()
    manifest = json.loads(original)
    items = [item for item in manifest["items"] if item["item_id"] == item_id]
    if len(items) != 1:
        raise ValueError("target item missing or duplicated")
    item = items[0]
    images = {}
    if sorted(entry["slot"] for entry in item["surfaces"]) != sorted(slots):
        raise ValueError("both surfaces must belong to this export")
    for entry in item["surfaces"]:
        if entry.get("error"):
            continue
        image = (export / entry["image"]).resolve()
        if not image.is_relative_to(export.resolve()) or image.stat().st_size > max_payload:
            raise ValueError("invalid image path or size")
        raw = image.read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise ValueError("manifest and images still changing")
        images[entry["slot"]] = base64.b64encode(raw).decode("ascii")
    if path.read_bytes() != original:
        raise ValueError("export changed during transfer preparation")
    bundle = {"manifest": manifest, "images": images}
    if any("price" in row or "rarity" in row for row in manifest["items"]):
        bundle["catalog"] = [{key: row[key] for key in ("item_id", "name", "rarity", "price")}
                             for row in manifest["items"]]
    manifest["items"] = [item]
    payload = json.dumps(bundle, ensure_ascii=False).encode()
    if len(payload) > max_payload:
        raise ValueError("export exceeds transfer limit")
    return payload


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def upload(origin, token, payload):
    url = urlsplit(origin)
    if not url.netloc or url.username or url.password or url.query or url.fragment or url.path not in ("", "/"):
        raise ValueError("expected service origin")
    if url.scheme != "https" and not (url.scheme == "http" and url.hostname in ("127.0.0.1", "::1")):
        raise ValueError("HTTPS is required")
    request = Request(origin.rstrip("/") + "/unity/export", data=payload,
                      headers={"Content-Type": "application/json"})
    request.add_unredirected_header("Authorization", "Bearer " + token)
    with build_opener(NoRedirect).open(request, timeout=90) as response:
        return response.status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--item", default="moonlight-hat")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    load_env()
    origin, token = os.getenv("TRACKY_PUBLIC_URL"), os.getenv("TRACKY_UPLOAD_TOKEN")
    if not origin or not token:
        parser.error("Set TRACKY_PUBLIC_URL and TRACKY_UPLOAD_TOKEN on the Unity computer")
    export = args.project.resolve() / "Exports" / "shop"
    last = None
    while True:
        try:
            manifest = (export / "manifest.json").read_bytes()
            if manifest != last:
                payload = pack(export, args.item)
                upload(origin, token, payload)
                last = manifest
                print("Unity export accepted", flush=True)
            if args.once:
                return
        except (ValueError, KeyError, OSError, URLError) as error:
            message = f"HTTP {error.code}" if isinstance(error, HTTPError) else type(error).__name__
            if args.once:
                raise SystemExit("Unity transfer failed: " + message) from None
            print("Unity transfer pending: " + message, flush=True)
            time.sleep(8)
        time.sleep(1)


if __name__ == "__main__":
    main()
