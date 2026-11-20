"""Build the offline page and source-region directory from the verification database."""

import json, html, os, tempfile
from pathlib import Path

e = lambda x: html.escape(str(x), quote=True)


def publish_map(db, base):
    title = html.escape(base.parent.name)
    total = db.execute("select count(*) from pages").fetchone()[0]
    data = [
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>DrawingDesk page map</title><style>body{font:16px/1.45 Arial,sans-serif;max-width:1150px;margin:24px auto;padding:0 20px;color:#14334b}h1{border-top:6px solid #21568b;padding-top:14px}a{color:#12507b}summary{cursor:pointer;padding:9px 2px}details{border-bottom:1px solid #d7dfe4}input{padding:8px;width:min(500px,90%)}table{border-collapse:collapse;width:100%;margin:10px 0}td,th{text-align:left;vertical-align:top;border-bottom:1px solid #ddd;padding:4px 6px}th{background:#edf3f7}small{color:#42596b}code{overflow-wrap:anywhere}.red-layer{background:#fff8f8;border:1px solid #f8b4b4;border-radius:6px;padding:12px;margin:12px 0}.red-layer h4{margin:0 0 8px 0;color:#c81e1e;font-size:15px;display:flex;align-items:center;gap:8px}.badge-red{background:#e02424;color:#fff;font-size:11px;font-weight:bold;padding:2px 7px;border-radius:10px;text-transform:uppercase}.poly-svg{border:1px solid #d1d5db;background:#fff;margin:8px 0;display:block;max-width:100%}</style><h1>DrawingDesk page map</h1>',
        f'<p>{title} · {total} physical pages. Expand a sheet for the source PDF, mapped regions, reviewer red polygons and review coverage. Coordinates are PDF points from the top-left of the displayed page. For a mapped callout, use the relationship lookup to see whether its item, room, schedule or definition has been checked.</p><p><a href="../SOP.md">Verification workflow</a> · <a href="Change%20log.md">Change log</a></p><label>Find a sheet, package, heading or record category<br><input type="search" id="find"></label> <span id="total" role="status"></span>',
    ]
    sources = {r["sha"]: r["file_path"] for r in db.execute("select * from sources")}
    for p in db.execute("select * from pages order by trade,set_id,pdf_page"):
        pid = p["page_id"]
        groups = db.execute(
            "select * from blocks where page_id=? order by id", (pid,)
        ).fetchall()
        n = db.execute(
            "select count(*) from current_checks where page_id=?", (pid,)
        ).fetchone()[0]
        title = f"{p['sheet']} · {p['title']}"
        url = Path(sources[p["sha"]]).as_uri() + "#page=" + str(p["pdf_page"])
        data.append(
            f'<details class="pg" id="{e(pid)}"><summary><b>{e(title)}</b> · {e(p["set_id"])} p. {p["pdf_page"]} · {n} reviewed fields</summary>'
        )
        data.append(
            f'<p><a href="{e(url)}">Open original drawing at physical page {p["pdf_page"]}</a> · <code>{e(pid)}</code></p>'
        )
        if n:
            scopes = [
                f"{r[0]} ({r[1]})"
                for r in db.execute(
                    "select scope,count(*) from current_checks where page_id=? group by scope order by scope",
                    (pid,),
                )
            ]
            data.append(
                "<p><b>Recorded field checks</b> " + e(", ".join(scopes)) + "</p>"
            )
        if p["gaps"] and json.loads(p["gaps"]):
            data.append(
                "<p><b>Intake gaps</b> " + e(" ".join(json.loads(p["gaps"]))) + "</p>"
            )
        checks = db.execute(
            "select event,scope,row_key,label,field,box,status,reason,image from current_checks where page_id=? order by event",
            (pid,),
        ).fetchall()
        reviewer_items = []
        for c in checks:
            try:
                bdata = json.loads(c["box"])
                if c["status"] == "open" or len(bdata) >= 6 or c["image"]:
                    reviewer_items.append((c, bdata))
            except Exception:
                pass
        if reviewer_items:
            data.append(
                f'<div class="red-layer"><h4><span class="badge-red">Reviewer Layer</span> {len(reviewer_items)} red polygon / open candidate regions</h4>'
                f'<p><small>Reviewer polygons and unverified raster text candidates. Focus on red regions on the sheet before marking verified.</small></p>'
            )
            pw = p["width"] or 800
            ph = p["height"] or 600
            svg_w = 400
            svg_h = max(100, round(svg_w * (ph / pw), 1))
            svg_parts = [
                f'<svg class="poly-svg" viewBox="0 0 {pw} {ph}" width="{svg_w}" height="{svg_h}">'
                f'<rect x="0" y="0" width="{pw}" height="{ph}" fill="#fbfcfd" stroke="#cbd5e1" stroke-width="1.5"/>'
            ]
            for c, bdata in reviewer_items:
                scolor = "#e02424" if c["status"] == "open" else "#d97706"
                tip = e(f"{c['label']} ({c['scope']}): {c['reason'] or c['status']}")
                if len(bdata) == 4:
                    bx, by, bX, bY = bdata
                    svg_parts.append(
                        f'<rect x="{bx:.1f}" y="{by:.1f}" width="{(bX-bx):.1f}" height="{(bY-by):.1f}" fill="rgba(224,36,36,0.2)" stroke="{scolor}" stroke-width="2"><title>{tip}</title></rect>'
                    )
                elif len(bdata) >= 6:
                    pts = " ".join(f"{bdata[i]:.1f},{bdata[i+1]:.1f}" for i in range(0, len(bdata), 2))
                    svg_parts.append(
                        f'<polygon points="{pts}" fill="rgba(224,36,36,0.25)" stroke="{scolor}" stroke-width="2"><title>{tip}</title></polygon>'
                    )
            svg_parts.append("</svg>")
            data.append("".join(svg_parts))
            data.append(
                "<table><tr><th>Label / Scope</th><th>Status</th><th>Geometry</th><th>Reason / Basis</th><th>Evidence crop</th></tr>"
            )
            for c, bdata in reviewer_items:
                sbadge = f'<span class="badge-red">{e(c["status"])}</span>' if c["status"] == "open" else f'<span>{e(c["status"])}</span>'
                geom_type = "Polygon" if len(bdata) >= 6 else "Rectangle"
                geom_str = f"{geom_type} ({len(bdata)//2} pts)" if len(bdata) >= 6 else ", ".join(f"{x:.1f}" for x in bdata)
                crop_link = f'<a href="{e(c["image"])}">crop.png</a>' if c["image"] else '<small>none</small>'
                data.append(
                    f'<tr><td><b>{e(c["label"])}</b><br><small>{e(c["scope"])} · {e(c["field"])}</small></td>'
                    f'<td>{sbadge}</td><td><code>{e(geom_str)}</code></td><td>{e(c["reason"] or "")}</td>'
                    f'<td>{crop_link}</td></tr>'
                )
            data.append("</table></div>")
        else:
            data.append(
                '<p><small><b>Reviewer layer:</b> 0 open red polygons. All mapped regions on this page have passed current checks.</small></p>'
            )
        data.append(
            "<table><tr><th>Heading or item location</th><th>Map basis</th><th>Display bounds (left, top, right, bottom)</th></tr>"
        )
        for r in groups:
            bounds = ", ".join(f"{x:.1f}" for x in json.loads(r["box"]))
            data.append(
                f"<tr><td>{e(r['heading'])}</td><td>{e(r['origin'])}</td><td>{e(bounds)}</td></tr>"
            )
        data.append("</table></details>")
    data.append(
        """<script>const rows=Array.from(document.querySelectorAll('.pg'));function filter(){let query=document.getElementById('find').value.toLowerCase().trim();let shown=0;for(const row of rows){row.hidden=!row.textContent.toLowerCase().includes(query);if(!row.hidden)shown++;}document.getElementById('total').textContent=shown+' of '+rows.length+' pages';}document.getElementById('find').addEventListener('input',filter);filter();const selected=document.getElementById(location.hash.slice(1));if(selected)selected.open=true;</script></html>"""
    )
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=base, delete=False
    ) as f:
        f.write("\n".join(data))
        tmp = f.name
    os.replace(tmp, base / "Page map.html")
