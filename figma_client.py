"""Figma REST에서 파일 페이지, 이름 붙인 버전, 버전 고정 SVG를 읽는다."""

import json
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen


class FigmaError(Exception):
    def __init__(self, message, retry_after=0):
        super().__init__(message)
        self.retry_after = retry_after


class TargetError(ValueError):
    """승인 시점의 문서에서 대상을 하나로 식별할 수 없다."""


def descendants(node):
    for child in node.get("children", []):
        yield child
        yield from descendants(child)


def exactly_one(nodes, label):
    matches = list(nodes)
    if len(matches) != 1:
        raise TargetError(f"{label} 후보가 {len(matches)}개여서 대상을 식별할 수 없습니다.")
    return matches[0]


class FigmaClient:
    base = "https://api.figma.com"

    def __init__(self, file_key, token, *, oauth=False):
        self.oauth = oauth
        self.token = token
        self.file_path = "/v1/files/" + quote(file_key, safe="")
        self.image_path = "/v1/images/" + quote(file_key, safe="")

    def read(self, url, authenticated):
        parts = urlsplit(url)
        if parts.scheme != "https" or (authenticated and parts.netloc != "api.figma.com"):
            raise FigmaError("Figma 응답 URL의 출처를 확인할 수 없습니다.")
        request = Request(url)
        if authenticated:
            if self.oauth:
                request.add_unredirected_header("Authorization", "Bearer " + self.token)
            else:
                request.add_unredirected_header("X-Figma-Token", self.token)
        try:
            with urlopen(request, timeout=20) as response:
                return response.read()
        except HTTPError as error:
            retry = error.headers.get("Retry-After", "")
            retry_seconds = int(retry) if retry.isdigit() else 0
            endpoint = parts.path if authenticated else "승인 SVG 다운로드"
            message = f"Figma {endpoint} 조회 실패 (HTTP {error.code})"
            if error.code == 429:
                if retry.isdigit():
                    retry_time = datetime.now(timezone(timedelta(hours=9))) + timedelta(seconds=retry_seconds)
                    message += f" · 재시도 가능 {retry_time:%Y-%m-%d %H:%M:%S} KST"
                else:
                    message += " · 재시도 시각 미제공"
            raise FigmaError(message, retry_seconds) from error
        except (OSError, URLError, HTTPException) as error:
            raise FigmaError("Figma에 연결할 수 없습니다.") from error

    def get(self, path, **params):
        url = urljoin(self.base, path)
        if params:
            url += "?" + urlencode(params)
        return json.loads(self.read(url, authenticated=True))

    def revision(self):
        info = self.get(self.file_path + "/meta")["file"]
        return [info["version"], info["last_touched_at"]]

    def pages(self):
        document = self.get(self.file_path, depth=1)["document"]
        return {page["id"]: page["name"] for page in document["children"]
                if page["type"] == "CANVAS"}

    def approvals(self, prefix, approver_id, cursor=None, baseline=False):
        """역시간순 목록을 커서까지 읽고 새 승인만 시간순으로 반환한다."""
        path = self.file_path + "/versions"
        accepted = []
        visited = set()
        while path:
            if path in visited:
                raise FigmaError("Figma 버전 목록 페이지가 반복되었습니다.")
            visited.add(path)
            data = self.get(path)
            for version in data["versions"]:
                if cursor and (version["id"] == cursor["id"]
                               or version["created_at"] < cursor["created_at"]):
                    return accepted[::-1]
                label = version.get("label") or ""
                if not label.startswith(prefix) or not label[len(prefix):].strip():
                    continue
                if approver_id and version["user"]["id"] != approver_id:
                    continue
                accepted.append(version)
                if baseline:
                    return accepted
            path = (data.get("pagination") or {}).get("next_page")
        return accepted[::-1]

    def thumbnail(self, version_id, page_name, card_name, layer_name):
        # 한 번의 고정 버전 조회로 페이지, 카드와 썸네일을 같은 시점에서 식별한다.
        document = self.get(self.file_path, version=version_id)["document"]
        page = exactly_one((p for p in document["children"]
                            if p["type"] == "CANVAS" and p["name"] == page_name),
                           f"페이지 {page_name}")
        card = exactly_one((n for n in descendants(page) if n["name"] == card_name),
                           f"상품 카드 {card_name}")
        node = exactly_one((n for n in descendants(card) if n["name"] == layer_name),
                           f"썸네일 {layer_name}")
        images = self.get(self.image_path, ids=node["id"], format="svg", version=version_id)
        url = images["images"].get(node["id"])
        if not url:
            raise TargetError("승인 버전의 대상 썸네일을 SVG로 내보낼 수 없습니다.")
        return page["id"], node["id"], self.read(url, authenticated=False)
