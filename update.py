"""Fetch NSE index closes and rewrite the data block in index.html.

Uses only the Python standard library. If the sector data looks wrong it exits
with an error and leaves index.html exactly as it was.
"""
import calendar
import datetime as dt
import json
import pathlib
import re
import sys
import urllib.request

import stocks

URL = "https://mcp.nseindia.in/bhavcopy/cm/mcp"
PAGE = pathlib.Path(__file__).with_name("index.html")
MIN_SECTORS = 18  # fewer than this means NSE's reply is incomplete

# The 20 sectors on the page, each with the smaller indices merged into it.
# A sector's return is always its own NSE index. Merged indices are listed in
# its panel, and their stocks join the sector that fits their industry.
# NSE's name: (short name, {merged NSE name: short name})
SECTORS = {
    "Nifty Private Bank": ("Private Bank", {}),
    "Nifty Bank": ("Bank", {}),
    "Nifty PSU Bank": ("PSU Bank", {}),
    "Nifty Financial Services": ("Financial Services", {
        "Nifty NBFC": "NBFC",
        "Nifty Housing Finance": "Housing Finance",
        "Nifty Insurance": "Insurance",
        "Nifty Small Finance Banks & Microfinance Institutions": "Small Finance & Microfinance",
    }),
    "Nifty Capital Markets": ("Capital Markets", {}),
    "Nifty IT": ("IT", {
        "Nifty India Digital": "Digital",
        "Nifty AI Catalysts": "AI Catalysts",
    }),
    "Nifty Auto": ("Auto", {
        "Nifty EV & New Age Automotive": "EV & New Age Auto",
    }),
    "Nifty Pharma": ("Pharma", {
        "Nifty Healthcare Index": "Healthcare",
        "Nifty Hospitals": "Hospitals",
    }),
    "Nifty FMCG": ("FMCG", {
        "Nifty Sugar & Ethanol": "Sugar & Ethanol",
    }),
    "Nifty India Consumption": ("Consumption", {
        "Nifty Rural": "Rural",
    }),
    "Nifty Consumer Durables": ("Consumer Durables", {}),
    "Nifty Services Sector": ("Services", {
        "Nifty Consumer Services": "Consumer Services",
        "Nifty Retail": "Retail",
        "Nifty India Tourism": "Tourism",
        "Nifty India Internet": "Internet",
        "Nifty Telecommunications": "Telecom",
        "Nifty Media": "Media",
        "Nifty Transportation & Logistics": "Transport & Logistics",
    }),
    "Nifty Energy": ("Energy", {
        "Nifty Oil & Gas": "Oil & Gas",
        "Nifty Power": "Power",
        "Nifty CPSE": "CPSE",
    }),
    "Nifty Metal": ("Metal", {
        "Nifty Commodities": "Commodities",
    }),
    "Nifty Cement": ("Cement", {}),
    "Nifty Chemicals": ("Chemicals", {}),
    "Nifty Realty": ("Realty", {
        "Nifty REITs & InvITs": "REITs & InvITs",
    }),
    "Nifty Infrastructure": ("Infrastructure", {
        "Nifty Construction": "Construction",
        "Nifty India Railways PSU": "Railways PSU",
    }),
    "Nifty Capital Goods": ("Capital Goods", {
        "Nifty India Manufacturing": "Manufacturing",
    }),
    "Nifty India Defence": ("Defence", {}),
}
NAMES = {n: short for n, (short, _) in SECTORS.items()}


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

    def call(self, tool, **arguments):
        result = self.send("tools/call", {"name": tool, "arguments": arguments})
        text = "".join(c.get("text", "") for c in result.get("content", []))
        if result.get("isError"):
            raise RuntimeError(f"NSE error: {text[:300]}")
        return json.loads(text)

    def closes(self, date):
        """Return (actual trading date, {index name: close})."""
        snapshot = self.call("get_index_snapshot", date=date, filter="")
        day = dt.date.fromisoformat(snapshot["date"])
        return day, {i["indexName"]: i["close"] for i in snapshot["indices"] if i.get("close")}


def months_before(day, n):
    """Same day n months earlier, or that month's last day if it is shorter."""
    year, month = divmod(day.year * 12 + day.month - 1 - n, 12)
    last = calendar.monthrange(year, month + 1)[1]
    return dt.date(year, month + 1, min(day.day, last))


def main():
    nse = Nse()
    latest, now = nse.closes("today")
    one = dt.timedelta(days=1)

    # NSE returns the nearest earlier trading day when a date is a holiday.
    day1 = nse.closes(str(latest - one))
    snapshots = {
        "day": [day1, nse.closes(str(day1[0] - one))],
        "week": [nse.closes(str(latest - 7 * one)), nse.closes(str(latest - 14 * one))],
        "month": [nse.closes(str(months_before(latest, 1))), nse.closes(str(months_before(latest, 2)))],
    }
    dates = {"latest": str(latest)}
    for period, ((start, before), (earlier_start, earlier)) in snapshots.items():
        if not latest > start > earlier_start:
            sys.exit(f"{period}: dates are out of order: {latest}, {start}, {earlier_start}")
        count = sum(n in now and n in before and n in earlier for n in SECTORS)
        print(f"{period}: {latest}, {start}, {earlier_start}: {count} of {len(SECTORS)} sectors")
        if count < MIN_SECTORS:
            sys.exit("Too few sectors, so the page was left unchanged")
        dates[period] = [str(start), str(earlier_start)]

    # A missing value stays null, never guessed. The page then leaves that
    # index out of the period that needs it.
    columns = [now] + [closes for pair in snapshots.values() for _, closes in pair]
    def row(name, short):
        return [short] + [c.get(name) for c in columns]

    rows = [row(n, short) for n, short in NAMES.items() if n in now]
    parts = {short: [row(n, s) for n, s in merged.items() if n in now]
             for short, merged in SECTORS.values() if merged}

    page = PAGE.read_text(encoding="utf-8")
    shown = re.search(r'"latest": "([\d-]+)"', page)
    if shown and str(latest) < shown[1]:
        sys.exit(f"NSE returned {latest}, older than the page's {shown[1]}")
    try:
        moves, sectors = stocks.fetch(Nse, NAMES, latest, {p: pair[0][0] for p, pair in snapshots.items()})
        problem = None
    except Exception as e:  # the sector ranking is still worth publishing
        moves, sectors, problem = {}, {}, f"Stock data failed, so the page has none: {e!r}"

    def lines(items):
        return ",\n".join(items).replace("<", "\\u003c")  # keep text from closing the script tag

    data = lines(json.dumps(r) for r in rows)
    part_data = lines(f"{json.dumps(k)}:{json.dumps(v)}" for k, v in parts.items())
    stock_data = lines(f"{json.dumps(k)}:{json.dumps(v)}" for k, v in moves.items())
    sector_data = lines(f"{json.dumps(NAMES[k])}:{json.dumps(v)}" for k, v in sectors.items())
    block = f"const DATES={json.dumps(dates)};\nconst DATA=[\n{data}\n];\n"
    block += f"const MERGED={{\n{part_data}\n}};\n"
    block += f"const STOCKS={{\n{stock_data}\n}};\nconst SECTORS={{\n{sector_data}\n}};\n"
    new, count = re.subn(r"(// DATA-START[^\n]*\n).*?(// DATA-END)",
                         lambda m: m[1] + block + m[2], page, flags=re.S)
    if count != 1:
        sys.exit("Data markers not found in index.html")
    PAGE.write_text(new, encoding="utf-8")
    if problem:
        sys.exit(problem)


if __name__ == "__main__":
    main()
