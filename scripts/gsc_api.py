"""Search Console API, read-only, with OAuth on the user's own Google account.

  gsc_api.py login                 # once: opens the browser, saves a refresh token
  gsc_api.py sites                 # properties this account can access
  gsc_api.py query <site> <body.json|-> # searchAnalytics.query, JSON response on stdout
  gsc_api.py inspect <site> <url>  # urlInspection.index.inspect
  gsc_api.py export-perf <site> <start> <end> <out-Performance.zip>   # for gsc_parse.py
  gsc_api.py export-coverage <site> <urls.txt> <out-Coverage.zip>     # URL-by-URL inspection

<site> is the property exactly as `sites` lists it: "sc-domain:example.com" or "https://example.com/".
Files: ~/.config/seo-report/gsc/oauth-client.json (a "Desktop app" OAuth client the user creates in
Google Cloud, see SETUP.md), ~/.config/seo-report/gsc/token.json (written by login, mode 600).
Nothing leaves the user's machine except the calls to Google.
"""
import base64, hashlib, http.server, json, os, secrets, sys, time, webbrowser
import urllib.error, urllib.parse, urllib.request

DIR = os.path.expanduser("~/.config/seo-report/gsc")
CLIENT = os.path.join(DIR, "oauth-client.json")
TOKEN = os.path.join(DIR, "token.json")
SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
API = "https://searchconsole.googleapis.com"


def client():
    if not os.path.exists(CLIENT):
        sys.exit(f"Missing {CLIENT}: create a Desktop OAuth client in Google Cloud and save its JSON there "
                 "(SETUP.md → Search Console API).")
    return json.load(open(CLIENT))["installed"]


def post_form(url, fields):
    data = urllib.parse.urlencode(fields).encode()
    try:
        return json.load(urllib.request.urlopen(url, data))
    except urllib.error.HTTPError as e:
        sys.exit(f"Error {e.code}: {e.read().decode()[:500]}")


def login():
    c = client()
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    got = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if "code" in q or "error" in q:
                got.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("Done, you can close this tab.".encode())

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    redirect = f"http://127.0.0.1:{srv.server_port}"
    url = c["auth_uri"] + "?" + urllib.parse.urlencode({
        "client_id": c["client_id"], "redirect_uri": redirect, "response_type": "code",
        "scope": SCOPE, "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256",
    })
    print("Opening the browser. If it doesn't open, go to:\n" + url, flush=True)
    webbrowser.open(url)
    srv.timeout = 600
    deadline = time.time() + 600
    while not got and time.time() < deadline:
        srv.handle_request()
    if got.get("state") != state or "code" not in got:
        sys.exit(f"Login failed: {got or 'timeout'}")
    tok = post_form(c["token_uri"], {
        "code": got["code"], "client_id": c["client_id"], "client_secret": c["client_secret"],
        "redirect_uri": redirect, "grant_type": "authorization_code", "code_verifier": verifier,
    })
    if "refresh_token" not in tok:
        sys.exit("Google did not send a refresh_token.")
    fd = os.open(TOKEN, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"refresh_token": tok["refresh_token"]}, f)
    print("Token saved to", TOKEN)


def access_token():
    if not os.path.exists(TOKEN):
        sys.exit("Not logged in: run `gsc_api.py login` first.")
    c = client()
    rt = json.load(open(TOKEN))["refresh_token"]
    return post_form(c["token_uri"], {
        "refresh_token": rt, "client_id": c["client_id"], "client_secret": c["client_secret"],
        "grant_type": "refresh_token",
    })["access_token"]


def call(path, body=None):
    req = urllib.request.Request(API + path, headers={"Authorization": "Bearer " + access_token()})
    if body is not None:
        req.data = json.dumps(body).encode()
        req.add_header("Content-Type", "application/json")
    try:
        return json.load(urllib.request.urlopen(req))
    except urllib.error.HTTPError as e:
        sys.exit(f"Error {e.code}: {e.read().decode()[:800]}")


def query_all(site, body):
    path = f"/webmasters/v3/sites/{urllib.parse.quote(site, safe='')}/searchAnalytics/query"
    rows, start = [], 0
    while True:
        r = call(path, {**body, "rowLimit": 25000, "startRow": start}).get("rows", [])
        rows += r
        if len(r) < 25000:
            return rows
        start += 25000


def csv_bytes(header, rows):
    import csv, io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue().encode()


def export_perf(site, start, end, out_zip):
    """Like the UI export (Queries/Pages/Countries/Devices/Dates/Filters), without the 1,000-row limit."""
    import zipfile
    names = {"query": ("Queries.csv", "Top queries"), "page": ("Pages.csv", "Top pages"),
             "country": ("Countries.csv", "Country"), "device": ("Devices.csv", "Device"),
             "date": ("Dates.csv", "Date")}
    with zipfile.ZipFile(out_zip, "w") as z:
        for dim, (fname, label) in names.items():
            rows = query_all(site, {"startDate": start, "endDate": end, "dimensions": [dim], "type": "web"})
            z.writestr(fname, csv_bytes([label, "Clicks", "Impressions", "CTR", "Position"], [
                [r["keys"][0], r["clicks"], r["impressions"], f"{100 * r['ctr']:.2f}%", round(r["position"], 2)]
                for r in rows]))
            print(f"{fname}: {len(rows)} rows", file=sys.stderr)
        z.writestr("Filters.csv", csv_bytes(["Filter", "Value"], [
            ["Search type", "Web"], ["Date", f"{start} – {end}"], ["Source", "Search Console API"]]))


def export_coverage(site, urls_file, out_zip):
    """Inspects every URL (e.g. from the sitemap) and groups by index state, like the Indexing → Pages export.

    The URL Inspection API allows ~2,000 calls/day per property: sample large sitemaps."""
    import collections, datetime, zipfile
    urls = [u.strip() for u in open(urls_file) if u.strip()]
    details, by_state = [], collections.defaultdict(list)
    for u in urls:
        r = call("/v1/urlInspection/index:inspect", {"inspectionUrl": u, "siteUrl": site, "languageCode": "en"})
        s = r.get("inspectionResult", {}).get("indexStatusResult", {})
        details.append({"url": u, **s})
        by_state[s.get("coverageState", "?")].append(u)
    indexed = sum(len(v) for k, v in by_state.items() if "indexed" in k.lower() and "not" not in k.lower())
    today = datetime.date.today().isoformat()
    with zipfile.ZipFile(out_zip, "w") as z:
        z.writestr("Chart.csv", csv_bytes(["Date", "Not indexed", "Indexed"], [[today, len(urls) - indexed, indexed]]))
        z.writestr("Critical issues.csv", csv_bytes(["Reason", "Source", "Validation", "Pages"], [
            [k, "URL Inspection (sitemap)", "", len(v)] for k, v in sorted(by_state.items(), key=lambda kv: -len(kv[1]))
            if not ("indexed" in k.lower() and "not" not in k.lower())]))
        z.writestr("inspections.json", json.dumps(details, ensure_ascii=False, indent=1))
    for k, v in sorted(by_state.items(), key=lambda kv: -len(kv[1])):
        print(f"{len(v):>4}  {k}", file=sys.stderr)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "login":
        login()
    elif cmd == "sites":
        print(json.dumps(call("/webmasters/v3/sites"), indent=1, ensure_ascii=False))
    elif cmd == "query":
        site, src = sys.argv[2], sys.argv[3]
        body = json.load(sys.stdin if src == "-" else open(src))
        path = f"/webmasters/v3/sites/{urllib.parse.quote(site, safe='')}/searchAnalytics/query"
        print(json.dumps(call(path, body), ensure_ascii=False))
    elif cmd == "inspect":
        site, url = sys.argv[2], sys.argv[3]
        print(json.dumps(call("/v1/urlInspection/index:inspect",
                              {"inspectionUrl": url, "siteUrl": site, "languageCode": "en"}),
                         ensure_ascii=False))
    elif cmd == "export-perf":
        export_perf(*sys.argv[2:6])
    elif cmd == "export-coverage":
        export_coverage(*sys.argv[2:5])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
