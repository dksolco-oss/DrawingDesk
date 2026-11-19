"""On-demand, loopback-only drawing item search using the same ranking as chat."""

from contextlib import closing
from functools import partial
import html
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import sqlite3
from urllib.parse import parse_qs, urlencode, urlsplit
import webbrowser

from common import within
from item_lookup import item_lookup
from item_search import search_response
from ledger import connect, source_current

CSS = """body{font:16px/1.5 system-ui,sans-serif;color:#183347;max-width:1060px;margin:3rem auto;padding:0 1rem}h1{font-size:2rem}input,select,button{font:inherit;padding:.45rem}input{width:min(26rem,85%)}button{background:#194f77;color:white;border:1px solid #194f77}form{display:flex;align-items:end;flex-wrap:wrap;gap:.6rem}label{display:grid;gap:.2rem}table{width:100%;border-collapse:collapse;margin-top:1rem}th,td{vertical-align:top;text-align:left;padding:.5rem;border-bottom:1px solid #cad4db}a{color:#125984}small{display:block;color:#435b6a}code{overflow-wrap:anywhere}"""


def e(v):
    return html.escape(str(v), quote=True)


def link(path, args):
    return e(path + "?" + urlencode(args))


def document(body):
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>DrawingDesk search</title><style>"
        + CSS
        + "</style><main>"
        + body
        + "</main></html>"
    )


def render_search(root, job, args):
    q = args.get("q", "").strip()
    trade = args.get("trade", "")
    with closing(connect(root)) as db:
        trades = [
            r[0] for r in db.execute("select distinct trade from pages order by trade")
        ]
    options = "".join(
        "<option" + (" selected" if t == trade else "") + ">" + e(t) + "</option>"
        for t in trades
    )
    parts = [
        "<h1>" + e(job) + " drawing search</h1>",
        '<form method="get" action="/"><label>Mark, item or room<input name="q" maxlength="180" autofocus placeholder="Search drawings" value="'
        + e(q)
        + '"></label><label>Trade<select name="trade"><option value="">All trades</option>'
        + options
        + "</select></label><button>Search</button></form>",
    ]
    if q:
        response = search_response(root, q, trade=trade or None, limit=12)
        hits = response["suggestions"]
        if response["status"] in ("verified", "open"):
            parts.append("<h2>" + e(response["selected"]["label"]) + "</h2>")
            parts.append(reading_details(response["answer"]))
        elif response.get("question"):
            parts.append("<p>" + e(response["question"]) + "</p>")
        if hits:
            parts.append(
                "<table><thead><tr><th>Possible match</th><th>Drawing</th><th>Evidence</th></tr></thead><tbody>"
            )
            for hit in hits:
                dest = {"page": hit["page"], "q": q, "trade": trade}
                if "row" in hit:
                    dest.update(row=hit["row"], scope=hit["scope"])
                else:
                    dest["record"] = hit["record"]
                matched = hit["matched_text"]
                parts.append(
                    '<tr><td><a href="'
                    + link("/item", dest)
                    + '">'
                    + e(hit["label"])
                    + "</a><small>"
                    + e(hit["scope"])
                    + "</small>"
                    + (
                        "<small>" + e(matched) + "</small>"
                        if matched != hit["label"]
                        else ""
                    )
                    + "</td><td>"
                    + e(hit["sheet"])
                    + " · PDF p. "
                    + str(hit["pdf_page"])
                    + "<small>"
                    + e(hit["issue"])
                    + "</small></td><td>"
                    + e(hit["evidence"])
                    + "</td></tr>"
                )
            parts.append("</tbody></table>")
        else:
            parts.append("<p>No close matches. Try fewer words or another trade.</p>")
    return document("".join(parts))


def render_item(root, args):
    back = (
        '<a href="'
        + link("/", {"q": args.get("q", ""), "trade": args.get("trade", "")})
        + '">Back to results</a>'
    )
    pid = args.get("page", "")
    if "record" in args:
        raw = within(root, root / "project.sqlite")
        with closing(sqlite3.connect(raw.as_uri() + "?mode=ro", uri=True)) as db:
            row = db.execute(
                "select label,source_text,heading,sheet_number,pdf_page,set_id,sha256,box_json from citations where page_id=? and record_id=?",
                (pid, args["record"]),
            ).fetchone()
        if not row:
            raise ValueError("Mapped record is unavailable.")
        with closing(connect(root)) as db:
            if source_current(root, db, pid)["sha"] != row[6]:
                raise ValueError("Source issue changed.")
        return document(
            back
            + "<h1>"
            + e(row[0])
            + "</h1><p>Mapped extraction · "
            + e(row[3])
            + " · PDF p. "
            + str(row[4])
            + " · "
            + e(row[5])
            + "</p><p>"
            + e(row[1])
            + "</p><p>"
            + e(row[2])
            + " · Display bounds <code>"
            + e(row[7])
            + "</code></p>"
        )
    if not args.get("row") or not args.get("scope") or not pid:
        raise ValueError("Select an item from the search results.")
    result = item_lookup(root, args["row"], page=pid, scope=args["scope"])
    return document(back + "<h1>" + e(args["row"]) + "</h1>" + reading_details(result))


def reading_details(result):
    vals = result["readings"]
    opens = result["open_decisions"]
    parts = []
    for page in result["pages"].values():
        parts.append(
            "<p>"
            + e(page["sheet"])
            + " · PDF p. "
            + str(page["pdf_page"])
            + " · "
            + e(page["issue"])
            + "</p>"
        )
    if vals:
        parts.append(
            "<table><tr><th>Verified field</th><th>Reading</th><th>Event</th></tr>"
        )
        for v in vals:
            value = v["value"]
            txt = (
                "Blank"
                if value is None
                else json.dumps(value, ensure_ascii=False)
                if isinstance(value, (list, dict))
                else value
            )
            parts.append(
                "<tr><td>"
                + e(v["field"])
                + "</td><td>"
                + e(txt)
                + "</td><td>"
                + str(v["event"])
                + "</td></tr>"
            )
        parts.append("</table>")
    for v in result["calculated_equivalents"]:
        parts.append(
            "<p>Scheduled cooling equivalent: "
            + e(v["schedule_equivalent_tons"])
            + " tons</p>"
        )
    for v in opens:
        parts.append("<p><b>Open</b> " + e(v["reason"]) + "</p>")
    return "".join(parts)


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, root, job, **kwargs):
        self.root = root
        self.job = job
        super().__init__(*args, **kwargs)

    def do_GET(self):
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            self.send_error(403)
            return
        url = urlsplit(self.path)
        params = {k: v[0] for k, v in parse_qs(url.query).items()}
        if any(len(v) > 240 for v in params.values()):
            self.send_error(400)
            return
        try:
            if url.path == "/":
                body = render_search(self.root, self.job, params)
            elif url.path == "/item":
                body = render_item(self.root, params)
            else:
                self.send_error(404)
                return
        except (OSError, ValueError, sqlite3.Error) as ex:
            self.send_error(400, str(ex))
            return
        data = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def browse(root, job):
    with HTTPServer(("127.0.0.1", 0), partial(Handler, root=root, job=job)) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(
            f"{url}  Close this console or press Ctrl+C to end the search session.",
            flush=True,
        )
        webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
