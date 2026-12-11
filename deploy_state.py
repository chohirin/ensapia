"""Prepare a portable, private copy of one existing Slack inspection."""

import argparse
import json
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

from tracky_evidence import EvidenceTable


def snapshot(config_file, samples, target, message_ts):
    config = json.loads(config_file.read_text())
    selected = [t for t in config["tables"] if t["message_ts"] == message_ts]
    if len(selected) != 1:
        raise ValueError("select exactly one existing receipt")
    table = EvidenceTable(selected[0], config_file.parent, config["team"])
    change = json.loads((samples / "change.json").read_text())
    if (change["release_id"], change["item"]["id"]) != (table.settings["release"], table.settings["item"]):
        raise ValueError("sample release or item differs from the Slack receipt")
    if target.exists():
        raise ValueError("destination must be new")
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(dir=target.parent, prefix=".tracky-import-"))
    try:
        for source in (table.database, table.report_db):
            with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as src, sqlite3.connect(temp / source.name) as dst:
                src.backup(dst)
        shutil.copytree(samples, temp / "samples")
        versions = table.report_db.parent / "approved-versions"
        if versions.is_dir():
            shutil.copytree(versions, temp / "approved-versions")
        selected[0]["publisher_db"] = table.database.name
        config["tables"] = selected
        config.pop("figma_keychain_account", None)
        (temp / "tracky.json").write_text(json.dumps(config, ensure_ascii=False))
        copy = EvidenceTable(selected[0], temp, config["team"])
        report = copy.read()[0]
        for approval in (report["approved"], report.get("previous")):
            if approval and not approval.get("input_error") and not (temp / "samples" / approval["path"]).is_file():
                raise ValueError("approval cache missing")
        temp.rename(target)
    finally:
        if temp.exists():
            shutil.rmtree(temp)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("samples", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--message", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    snapshot(args.config.resolve(), args.samples.resolve(), args.destination.resolve(), args.message)
