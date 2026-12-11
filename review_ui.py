"""두 상점 위치의 비교 결과와 카탈로그를 HTML로 표시한다."""

from datetime import datetime
from html import escape
from urllib.parse import quote, urlencode


status_labels = {"match": "반영 완료", "mismatch": "미반영", "review": "확인 필요"}


def image_url(path, checked_at):
    return "/mock/" + quote(path) + "?" + urlencode({"t": checked_at})


def rarity_text(code, labels):
    return f"{escape(labels[code])} ({escape(code)})"


def render_figure(path, caption, label, checked_at):
    return f"""
        <figure>
          <figcaption>{caption}</figcaption>
          <img src="{image_url(path, checked_at)}" alt="{escape(label)} {caption}">
        </figure>"""


def render_trace(trace):
    if not trace:
        return ""
    if "initial" not in trace:
        return "".join(render_trace(value) for value in trace.values() if isinstance(value, dict))
    initial = trace["initial"]
    rows = [f"<li>최초 전체 비교 · {status_labels[initial['status']]} · {escape(initial['reason'])}</li>"]
    for attempt in trace["attempts"]:
        source = attempt["observation"].get("path") or "경로 미확인"
        rows.append(f"<li>{escape(str(source))} · {status_labels[attempt['status']]} · "
                    f"{escape(attempt['reason'])}</li>")
    return "<details><summary>변경 부위 재확인 근거</summary><ol>" + "".join(rows) + "</ol></details>"


def render_surface(surface, result, previous_path, rarity_labels, checked_at, trace=None):
    label = surface["label"]
    status = result["status"]
    observed = render_figure(result["observed_path"], "실제 썸네일", label, checked_at)
    approved = render_figure(result["approved_path"], "현재 승인본", label, checked_at)
    previous_url = image_url(previous_path, checked_at)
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
        {render_trace(trace)}
        <footer class="evidence">
          <a href="{previous_url}">
            <img src="{previous_url}" alt="">이전 승인본</a>
          <a href="{escape(surface['evidence_url'])}">위치 근거 (샘플)</a>
        </footer>
      </article>"""


def render_catalog_item(item, catalog, checked_at):
    target = item["under_review"]
    tag = '<span class="target-label">검수 대상</span>' if target else ""
    return f"""
      <li class="catalog-item{' target' if target else ''}">
        <img src="{image_url(item['thumbnail'], checked_at)}" alt="{escape(item['name'])}">
        <div>
          <strong>{escape(item['name'])}</strong> {tag}
          <p>{rarity_text(item['rarity'], catalog['rarity_labels'])}
            · {item['price']} {escape(catalog['currency'])}</p>
        </div>
      </li>"""


def render_history(history, surfaces):
    entries = []
    for checked_at, results, *evidence in history:
        cells = []
        by_slot = {result["slot"]: result for result in results}
        for slot in surfaces:
            trace = evidence[0].get(slot, {}) if evidence else {}
            if slot not in by_slot:
                cells.append(f"<td>{escape(trace.get('reason', '⑥ 적용 제외 · 집계 제외'))}</td>")
                continue
            result = by_slot[slot]
            status = status_labels[result["status"]]
            cells.append(f"<td><strong>{status}</strong><br>{escape(result['reason'])}{render_trace(trace)}</td>")
        local_time = datetime.fromisoformat(checked_at).strftime("%Y-%m-%d %H:%M:%S.%f")
        entries.append(
            f'<tr><th scope="row"><time datetime="{escape(checked_at)}">{local_time}</time></th>'
            f'{"".join(cells)}</tr>'
        )
    headings = "".join(f'<th scope="col">{escape(s["label"])}</th>' for s in surfaces.values())
    return f"""
      <details class="history">
        <summary>검사 이력 ({len(history)}회)</summary>
        <div><table aria-label="검사 시각별 위치 판정과 이유">
          <thead><tr><th scope="col">검사 시각</th>{headings}</tr></thead>
          <tbody>{''.join(entries)}</tbody>
        </table></div>
      </details>"""


def render_watch(watch, delivery=None):
    pages, approved, error, inspection, history = watch.view()
    entries = "".join(f"<li>{escape(p['name'])} · {escape(p['status'])}</li>" for p in pages)
    version = ('<a href="' + escape(approved["url"]) + '">' + escape(approved["label"]) + '</a>'
               if approved else "기준 버전을 기다리는 중")
    problem = f'<p role="alert">{escape(error)}</p>' if error else ""
    panel = (f'<section aria-label="Figma 감시"><h2>Figma 감시</h2>'
             f'<p>최근 승인 {version}</p>{problem}<ul>{entries}</ul></section>')
    if approved and not inspection and not approved.get("input_error"):
        matched, total = watch.baseline_matches(approved)
        panel += f'<p>시작 기준 · 최근 승인본과 관측 이미지 일치 {matched}/{total}</p>'
    if delivery:
        state = delivery["error"] or ("게시 준비됨" if delivery["ready"] else "봇 접근 확인 중")
        link = (f' · <a href="{escape(delivery["permalink"])}">Slack 결과표</a>'
                if delivery["permalink"] else "")
        panel += f'<p>Slack {escape(delivery["channel"])} · {escape(state)}{link}</p>'
    if inspection:
        return render_review(inspection, history, panel)
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
      <meta http-equiv="refresh" content="15"><title>Figma 승인 대기</title>
      <link rel="stylesheet" href="/review.css"></head>
      <body><main class="bar-inner">{panel}</main></body></html>"""


def render_review(inspection, history, watch_panel=""):
    change, catalog = inspection.change, inspection.catalog
    results, checked_at = inspection.results, inspection.checked_at
    cards = "".join(
        render_surface(inspection.surfaces[result["slot"]], result, change["previous_path"],
                       catalog["rarity_labels"], checked_at, inspection.traces.get(result["slot"]))
        for result in results
    )
    items = "".join(render_catalog_item(item, catalog, checked_at) for item in catalog["items"])
    matched = sum(result["status"] == "match" for result in results)
    total = len(results)
    progress_label = "전체 반영 완료" if total and matched == total else "반영 완료 위치"
    for slot, trace in inspection.traces.items():
        if trace.get("excluded"):
            cards += f"<p>{escape(inspection.surfaces[slot]['label'])} · {escape(trace['reason'])}</p>"
    name = escape(change["item"]["name"])
    return f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  {'<meta http-equiv="refresh" content="15">' if watch_panel else ''}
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
    {watch_panel}
    <header class="overview">
      <div><h1>{name}</h1><p>{escape(change['change_summary'])}</p></div>
      <div class="actions">
        <div class="progress"><span>{progress_label}</span><strong>{matched} / {total}</strong></div>
        <form method="{'post' if watch_panel else 'get'}" action="/review"><button type="submit">재검사</button></form>
      </div>
    </header>
    <section class="surfaces" aria-label="위치별 검수 결과">{cards}</section>
    <section class="catalog" aria-labelledby="catalog-title">
      <h2 id="catalog-title">{escape(catalog['title'])}</h2>
      <ul>{items}</ul>
    </section>
    {render_history(history, inspection.surfaces)}
  </main>
</body>
</html>"""
