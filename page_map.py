"""Build the offline page and source-region directory from the verification database."""

import json, html, os, tempfile
from pathlib import Path

e = lambda x: html.escape(str(x), quote=True)


def publish_map(db, base):
    title = html.escape(base.parent.name)
    total = db.execute("select count(*) from pages").fetchone()[0]
    data = [
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>DrawingDesk page map</title><style>body{font:16px/1.45 Arial,sans-serif;max-width:1150px;margin:24px auto;padding:0 20px;color:#14334b}h1{border-top:6px solid #21568b;padding-top:14px}a{color:#12507b}summary{cursor:pointer;padding:9px 2px}details{border-bottom:1px solid #d7dfe4}input{padding:8px;width:min(500px,90%)}table{border-collapse:collapse;width:100%;margin:10px 0}td,th{text-align:left;vertical-align:top;border-bottom:1px solid #ddd;padding:4px 6px}th{background:#edf3f7}small{color:#42596b}code{overflow-wrap:anywhere}</style><h1>DrawingDesk page map</h1>',
        f'<p>{title} · {total} physical pages. Expand a sheet for the source PDF, mapped regions and review coverage. Coordinates are PDF points from the top-left of the displayed page. For a mapped callout, use the relationship lookup to see whether its item, room, schedule or definition has been checked.</p><p><a href="../SOP.md">Verification workflow</a> · <a href="Change%20log.md">Change log</a></p><label>Find a sheet, package, heading or record category<br><input type="search" id="find"></label> <span id="total" role="status"></span>',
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
