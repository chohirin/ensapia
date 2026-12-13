"""Unity 프로젝트가 내보낸 상점 그림을 읽어 검수에 넘긴다.

unity-shop/Assets/Editor/ShopExporter.cs 가 아이템을 저장할 때마다 위치별 그림과 목록을
파일로 내보낸다. 여기서는 그 파일을 읽어 검수용 샘플 폴더의 관측 그림을 갈아 끼우고,
달라졌으면 검사를 돌린다. 휴대폰도 화면 캡처도 쓰지 않는다.

    python unity_watch.py C:/Users/.../tracky-shop      지금 내보낸 것을 한 번 읽어 보기
"""

import hashlib
import json
import shutil
import sqlite3
import sys
from pathlib import Path

from tracky.figma_client import FigmaError
from tracky.safe_file import replace_file


export_folder = Path("Exports") / "shop"
poll_seconds = 2

# 검사를 못 돌렸을 때 다시 해 보기까지 기다리는 시간. Figma 조회 한도를 넘기지 않으려고 둔다.
retry_seconds = 30

# 앱에서 이 그림이 보이는 곳은 뽑기 화면이다. 표에 나가는 위치 이름도 이것으로 맞춘다.
slots = {"shop-list": "뽑기 목록", "shop-detail": "뽑기 상세"}


def prepare_samples(source, target, surfaces=slots):
    """관측 그림만 비운 검수용 샘플 폴더를 만든다. 원본 mock 폴더는 건드리지 않는다."""
    target.mkdir(parents=True, exist_ok=True)
    (target / "observed").mkdir(exist_ok=True)
    shutil.copytree(source / "shop", target / "shop", dirs_exist_ok=True)

    def read(name):
        return json.loads((source / name).read_text(encoding="utf-8"))

    def write(name, data):
        (target / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    change, locations, catalog = read("change.json"), read("surfaces.json"), read("shop-catalog.json")
    known = {surface["slot"]: surface for surface in locations["surfaces"]}
    locations["surfaces"] = [
        dict(known[slot], label=surfaces[slot], observed_path=f"observed/{slot}.png",
             evidence_url=f"/mock/observed/{slot}.png", evidence_label="Unity에서 내보낸 그림")
        for slot in surfaces
    ]
    for item in catalog["items"]:
        if item["under_review"]:
            item["thumbnail"] = "observed/shop-list.png"
    write("change.json", change)
    write("surfaces.json", locations)
    write("shop-catalog.json", catalog)
    return target


class UnityWatch:
    def __init__(self, project, samples, item_id, on_change=None):
        self.export = Path(project) / export_folder
        self.samples = Path(samples)
        self.item_id = item_id
        self.on_change = on_change
        self.state_path = self.samples / "unity-state.json"

    def latest(self):
        if not self.state_path.exists():
            return None
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def _save(self, state):
        temp = self.state_path.with_suffix(".tmp")
        temp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        replace_file(temp, self.state_path)

    def _read_surface(self, entry):
        """위치 하나의 그림을 읽는다. 믿을 수 없으면 그림 대신 이유를 돌려준다."""
        if entry is None:
            return None, "Unity 내보내기 목록에 이 위치가 없습니다."
        if entry.get("error"):
            return None, entry["error"]
        path = (self.export / entry["image"]).resolve()
        if not path.is_relative_to(self.export.resolve()):
            return None, "내보내기 폴더 밖의 그림을 가리킵니다."
        try:
            raw = path.read_bytes()
        except OSError as error:
            return None, f"그림 파일을 읽을 수 없습니다. {type(error).__name__}"
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            return None, "목록과 그림이 맞지 않습니다. 내보내는 중이거나 실패했습니다."
        return raw, None

    def check(self):
        """내보낸 것을 읽어 관측 그림을 맞추고, 아직 검사하지 않은 상태인지 돌려준다."""
        surfaces, exported_at, problem = {}, None, None
        try:
            manifest = json.loads((self.export / "manifest.json").read_text(encoding="utf-8"))
            exported_at = manifest["exported_at"]
            item = next(entry for entry in manifest["items"] if entry["item_id"] == self.item_id)
            entries = {surface["slot"]: surface for surface in item["surfaces"]}
        except (OSError, ValueError, KeyError, StopIteration) as error:
            entries, problem = {}, f"Unity 내보내기에서 {self.item_id}를 찾을 수 없습니다. {type(error).__name__}"

        for slot in slots:
            entry = entries.get(slot)
            raw, error = self._read_surface(entry)
            target = self.samples / "observed" / f"{slot}.png"
            if raw is None:
                # 예전 그림을 남겨 두면 못 읽은 것을 확인한 것처럼 판정한다. 지워서 확인 필요로 만든다.
                target.unlink(missing_ok=True)
            elif not target.exists() or target.read_bytes() != raw:
                temp = target.with_suffix(".tmp")
                temp.write_bytes(raw)
                replace_file(temp, target)
            surfaces[slot] = {"asset_path": (entry or {}).get("asset_path") or "",
                              "tint": (entry or {}).get("tint") or "",
                              "sha256": entry["sha256"] if raw else None,
                              "error": problem or error}

        previous = self.latest() or {}
        self._save({"exported_at": exported_at, "surfaces": surfaces, "inspected": previous.get("inspected")})
        return surfaces != previous.get("inspected")

    def mark_inspected(self):
        """검사가 끝난 뒤에만 적는다. 중간에 꺼지면 다시 켰을 때 이어서 검사한다."""
        state = self.latest()
        self._save(dict(state, inspected=state["surfaces"]))

    def step(self):
        """한 번 확인하고 필요하면 검사한다. 다음 확인까지 기다릴 시간을 돌려준다."""
        if not self.check():
            return poll_seconds
        if self.on_change and not self.on_change():
            return poll_seconds  # 승인 기준을 아직 읽지 못했다
        self.mark_inspected()
        for slot, surface in self.latest()["surfaces"].items():
            print(f"Unity 변화 검사 · {slots[slot]} · {surface['error'] or surface['asset_path']}", flush=True)
        return poll_seconds

    def run(self, stop):
        while not stop.is_set():
            try:
                delay = self.step()
            except (FigmaError, OSError, ValueError, KeyError, sqlite3.Error) as error:
                print(f"Unity 검사 확인 필요 · {error}", flush=True)
                delay = max(retry_seconds, getattr(error, "retry_after", 0))
            stop.wait(delay)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("사용법: python unity_watch.py <Unity 프로젝트 폴더>")
    found = json.loads((Path(sys.argv[1]) / export_folder / "manifest.json").read_text(encoding="utf-8"))
    print(f"{found['project']} · Unity {found['unity_version']} · 내보낸 시각 {found['exported_at']}")
    for entry in found["items"]:
        for surface in entry["surfaces"]:
            print(f"  {entry['name']} · {slots.get(surface['slot'], surface['slot'])}"
                  f" · {surface['error'] or surface['asset_path']}")
