"""달빛 모자 검수 화면에서 사용하는 SVG 썸네일 비교 함수."""

from io import BytesIO
from pathlib import Path
import xml.etree.ElementTree as ET

from PIL import Image, ImageOps
from resvg_py import svg_to_bytes


mock_dir = Path(__file__).resolve().parents[1] / "mock"
thumbnail_size = 256

# Unity 같은 다른 도구가 뽑은 그림. 우리가 SVG를 그린 결과와 테두리 픽셀이 조금씩 다르다.
raster_suffixes = (".png", ".jpg", ".jpeg")


def is_raster(path: str | Path) -> bool:
    return Path(path).suffix.lower() in raster_suffixes


def render_view(path: str | Path, expanded=False) -> Image.Image:
    """mock 폴더 기준 경로의 그림을 고정 크기 RGBA 이미지로 렌더링한다.

    판정, 영역 분석과 부위 재검사가 같은 그림을 보아야 하므로 렌더링은 이 함수 하나만 쓴다.
    expanded는 SVG의 보이는 영역을 두 배로 넓혀 바깥에 숨은 요소까지 그린다.
    """
    image_path = mock_dir / path
    if is_raster(image_path):
        with Image.open(image_path) as image:
            return ImageOps.pad(
                image.convert("RGBA"), (thumbnail_size, thumbnail_size), color=(0, 0, 0, 0)
            )
    source = image_path.read_text(encoding="utf-8-sig")
    if expanded:
        root = ET.fromstring(source)
        bounds = root.get("viewBox")
        if bounds:
            x, y, w, h = map(float, bounds.replace(",", " ").split())
        else:
            x = y = 0
            w, h = (float(root.get(key, "").removesuffix("px")) for key in ("width", "height"))
        root.set("viewBox", f"{x-w/2} {y-h/2} {2*w} {2*h}")
        source = ET.tostring(root, encoding="unicode")
    png = svg_to_bytes(
        svg_string=source,
        resources_dir=str(image_path.parent),
        width=thumbnail_size,
        height=thumbnail_size,
        dpi=96,
    )
    with Image.open(BytesIO(png)) as image:
        # resvg는 종횡비를 유지하므로 남는 영역을 투명하게 채운다.
        return ImageOps.pad(
            image.convert("RGBA"), (thumbnail_size, thumbnail_size), color=(0, 0, 0, 0)
        )


render_image = render_view


def compare_thumbnail(
    slot: str,
    previous_path: str | Path,
    approved_path: str | Path,
    observed_path: str | Path,
) -> dict[str, str]:
    """JSON 폴더 기준 경로에서 세 파일을 새로 읽고 원래 경로와 판정을 반환한다."""
    pixels = {}
    try:
        for label, path in (
            ("이전 승인본", previous_path),
            ("현재 승인본", approved_path),
            ("실제 썸네일", observed_path),
        ):
            pixels[label] = render_view(path).tobytes()
    except FileNotFoundError:
        status, reason = "review", f"{label} 파일이 없어 픽셀을 비교할 수 없습니다."
    except (OSError, ValueError):
        status, reason = "review", f"{label} 파일을 읽거나 렌더링할 수 없어 픽셀을 비교할 수 없습니다."
    else:
        observed = pixels["실제 썸네일"]
        if observed == pixels["현재 승인본"]:
            status, reason = "match", "실제 썸네일의 픽셀이 현재 승인본과 일치합니다."
            try:
                if render_view(approved_path, True).tobytes() != render_view(observed_path, True).tobytes():
                    status, reason = "review", "기본 보기에서는 현재 승인본과 같지만 영역을 넓힌 보기에서 차이가 있습니다."
            except (ET.ParseError, OSError, ValueError):
                status, reason = "review", "현재 승인본과 기본 보기는 같지만 넓힌 보기를 확인할 수 없습니다."
        elif observed == pixels["이전 승인본"]:
            status, reason = "mismatch", "실제 썸네일의 픽셀이 이전 승인본과만 일치합니다."
        else:
            status, reason = "review", "실제 썸네일의 픽셀이 이전 승인본과 현재 승인본 모두와 다릅니다."

    return {
        "slot": slot,
        "status": status,
        "reason": reason,
        "observed_path": str(observed_path),
        "approved_path": str(approved_path),
    }
