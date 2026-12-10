"""두 상점 위치의 비교 결과와 카탈로그를 HTML로 표시한다."""

from html import escape
from urllib.parse import quote


status_labels = {"match": "반영 완료", "mismatch": "미반영", "review": "확인 필요"}


def image_url(path):
    return "/mock/" + quote(path)


def rarity_text(code, labels):
    return f"{escape(labels[code])} ({escape(code)})"


def render_figure(path, caption, label):
    return f"""
        <figure>
          <figcaption>{caption}</figcaption>
          <img src="{image_url(path)}" alt="{escape(label)} {caption}">
        </figure>"""


def render_surface(surface, result, previous_path, rarity_labels):
    label = surface["label"]
    status = result["status"]
    observed = render_figure(result["observed_path"], "실제 썸네일", label)
    approved = render_figure(result["approved_path"], "현재 승인본", label)
    return f"""
      <article class="surface" id="{escape(result['slot'])}">
        <header class="surface-heading">
          <div>
            <h2>{escape(label)}</h2>
            <p class="meta">{rarity_text(surface['rarity'], rarity_labels)}
              <span>담당 {escape(surface['owner'])}</span></p>
          </div>
          <strong class="status {status}">{status_labels[status]}</strong>
        </header>
        <div class="comparison">{observed}{approved}</div>
        <p class="reason">{escape(result['reason'])}</p>
        <footer class="evidence">
          <a href="{image_url(previous_path)}">
            <img src="{image_url(previous_path)}" alt="">이전 승인본</a>
          <a href="{escape(surface['evidence_url'])}">위치 근거 (샘플)</a>
        </footer>
      </article>"""


def render_catalog_item(item, catalog):
    target = item["under_review"]
    tag = '<span class="target-label">검수 대상</span>' if target else ""
    return f"""
      <li class="catalog-item{' target' if target else ''}">
        <img src="{image_url(item['thumbnail'])}" alt="{escape(item['name'])}">
        <div>
          <strong>{escape(item['name'])}</strong> {tag}
          <p>{rarity_text(item['rarity'], catalog['rarity_labels'])}
            · {item['price']} {escape(catalog['currency'])}</p>
        </div>
      </li>"""


def render_review(change, catalog, surfaces, results):
    cards = "".join(
        render_surface(surfaces[result["slot"]], result, change["previous_path"], catalog["rarity_labels"])
        for result in results
    )
    items = "".join(render_catalog_item(item, catalog) for item in catalog["items"])
    matched = sum(result["status"] == "match" for result in results)
    total = len(results)
    progress_label = "전체 반영 완료" if matched == total else "반영 완료 위치"
    name = escape(change["item"]["name"])
    return f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{name} · 썸네일 검수</title>
  <link rel="stylesheet" href="/review.css">
</head>
<body>
  <header class="topbar"><div class="bar-inner">
    <strong class="brand">썸네일 검수</strong>
    <small>배포 <code>{escape(change['release_id'])}</code></small>
  </div></header>
  <main>
    <header class="overview">
      <div><h1>{name}</h1><p>{escape(change['change_summary'])}</p></div>
      <div class="progress"><span>{progress_label}</span><strong>{matched} / {total}</strong></div>
    </header>
    <section class="surfaces" aria-label="위치별 검수 결과">{cards}</section>
    <section class="catalog" aria-labelledby="catalog-title">
      <h2 id="catalog-title">{escape(catalog['title'])}</h2>
      <ul>{items}</ul>
    </section>
  </main>
</body>
</html>"""
