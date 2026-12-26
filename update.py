"""Fetch NSE index closes and rewrite the data block in index.html.

Uses only the Python standard library. If anything looks wrong it exits with
an error and leaves index.html exactly as it was.
"""
import datetime as dt
import json
import pathlib
import re
import sys
import urllib.request

URL = "https://mcp.nseindia.in/bhavcopy/cm/mcp"
PAGE = pathlib.Path(__file__).with_name("index.html")
MIN_INDICES = 35  # fewer than this means NSE's reply is incomplete

# NSE's name: short name shown on the page
INDICES = {
    "Nifty Auto": "Auto",
    "Nifty Bank": "Bank",
    "Nifty Energy": "Energy",
    "Nifty FMCG": "FMCG",
    "Nifty IT": "IT",
    "Nifty Media": "Media",
    "Nifty Metal": "Metal",
    "Nifty Pharma": "Pharma",
    "Nifty PSU Bank": "PSU Bank",
    "Nifty Realty": "Realty",
    "Nifty Private Bank": "Private Bank",
    "Nifty Oil & Gas": "Oil & Gas",
    "Nifty Consumer Durables": "Consumer Durables",
    "Nifty Consumer Services": "Consumer Services",
    "Nifty Capital Goods": "Capital Goods",
    "Nifty Telecommunications": "Telecom",
    "Nifty Chemicals": "Chemicals",
    "Nifty Cement": "Cement",
    "Nifty Power": "Power",
    "Nifty Construction": "Construction",
    "Nifty Retail": "Retail",
    "Nifty Insurance": "Insurance",
    "Nifty NBFC": "NBFC",
    "Nifty Housing Finance": "Housing Finance",
    "Nifty Hospitals": "Hospitals",
    "Nifty Sugar & Ethanol": "Sugar & Ethanol",
    "Nifty Small Finance Banks & Microfinance Institutions": "Small Finance & Microfinance",
    "Nifty Capital Markets": "Capital Markets",
    "Nifty India Defence": "Defence",
    "Nifty India Railways PSU": "Railways PSU",
    "Nifty EV & New Age Automotive": "EV & New Age Auto",
    "Nifty India Digital": "Digital",
    "Nifty India Internet": "Internet",
    "Nifty India Tourism": "Tourism",
    "Nifty Rural": "Rural",
    "Nifty Transportation & Logistics": "Transport & Logistics",
    "Nifty India Manufacturing": "Manufacturing",
    "Nifty Infrastructure": "Infrastructure",
    "Nifty CPSE": "CPSE",
    "Nifty Commodities": "Commodities",
    "Nifty India Consumption": "Consumption",
    "Nifty AI Catalysts": "AI Catalysts",
    "Nifty REITs & InvITs": "REITs & InvITs",
    "Nifty Healthcare Index": "Healthcare",
}


class Nse:
    """A minimal MCP client (Streamable HTTP)."""

    def __init__(self, url=URL):
        self.url, self.session, self.version, self.id = url, None, None, 0
        result = self.send("initialize", {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "sector-leaderboard", "version": "1.0"},
        })
        self.version = result["protocolVersion"]
        self.send("notifications/initialized", notify=True)

    def send(self, method, params=None, notify=False):
        body = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            body["params"] = params
        if not notify:
            self.id += 1
            body["id"] = self.id
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream",
                   "User-Agent": "sector-leaderboard/1.0"}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        if self.version:
            headers["MCP-Protocol-Version"] = self.version
        request = urllib.request.Request(self.url, json.dumps(body).encode(), headers)
        with urllib.request.urlopen(request, timeout=60) as reply:
            self.session = reply.headers.get("Mcp-Session-Id") or self.session
            if notify:
                return None
            if "text/event-stream" in reply.headers.get("Content-Type", ""):
                return self.result(self.events(reply))
            return self.result([json.load(reply)])

    @staticmethod
    def events(reply):
        data = []
        for raw in reply:
            line = raw.decode().rstrip("\r\n")
            if line.startswith("data:"):
                data.append(line[5:].removeprefix(" "))
            elif not line and data:
                yield json.loads("\n".join(data))
                data = []
        if data:
            yield json.loads("\n".join(data))

    def result(self, messages):
        for message in messages:
            if message.get("id") == self.id:
                if "error" in message:
                    raise RuntimeError(f"NSE error: {message['error']}")
                return message["result"]
        raise RuntimeError("NSE sent no answer")

    def closes(self, date):
        """Return (actual trading date, {index name: close})."""
        result = self.send("tools/call", {
            "name": "get_index_snapshot", "arguments": {"date": date, "filter": ""}})
        text = "".join(c.get("text", "") for c in result.get("content", []))
        if result.get("isError"):
            raise RuntimeError(f"NSE error: {text[:300]}")
        snapshot = json.loads(text)
        day = dt.date.fromisoformat(snapshot["date"])
        return day, {i["indexName"]: i["close"] for i in snapshot["indices"] if i.get("close")}


def main():
    nse = Nse()
    latest, now = nse.closes("today")
    week, before = nse.closes(str(latest - dt.timedelta(days=7)))
    fortnight, earlier = nse.closes(str(latest - dt.timedelta(days=14)))
    if not latest > week > fortnight:
        sys.exit(f"Dates are out of order: {latest}, {week}, {fortnight}")

    # An index with a missing value is left out, never guessed.
    rows = [[short, now[n], before[n], earlier[n]] for n, short in INDICES.items()
            if n in now and n in before and n in earlier]
    print(f"{latest}: {len(rows)} of {len(INDICES)} indices")
    if len(rows) < MIN_INDICES:
        sys.exit("Too few indices, so the page was left unchanged")

    page = PAGE.read_text(encoding="utf-8")
    shown = re.search(r"const DATES=\[[\"']([\d-]+)", page)
    if shown and str(latest) < shown[1]:
        sys.exit(f"NSE returned {latest}, older than the page's {shown[1]}")
    dates = json.dumps([str(latest), str(week), str(fortnight)])
    data = ",\n".join(json.dumps(r) for r in rows)
    block = f"const DATES={dates};\nconst DATA=[\n{data}\n];\n"
    new, count = re.subn(r"(// DATA-START[^\n]*\n).*?(// DATA-END)",
                         lambda m: m[1] + block + m[2], page, flags=re.S)
    if count != 1:
        sys.exit("Data markers not found in index.html")
    PAGE.write_text(new, encoding="utf-8")


if __name__ == "__main__":
    main()
