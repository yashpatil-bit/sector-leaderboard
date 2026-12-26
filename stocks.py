"""Work out how each sector's stocks moved, for the panel behind each card.

Sector lists come from NSE Indices, prices from NSE's daily bhavcopy, and
splits and bonuses from NSE's corporate-action data.
"""
import csv
import io
import re
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor

LIST_SITES = ("https://www.niftyindices.com/IndexConstituent/",
              "https://nsearchives.nseindia.com/content/indices/")
PRICES = "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{:%Y%m%d}_F_0000.csv.zip"
SERIES = {"EQ", "BE", "BZ", "RR", "IV"}  # shares, REITs and InvITs
WORKERS = 4  # keep the load on NSE light

# Events that change the price but have no simple ratio to correct it with
UNADJUSTABLE = re.compile(r"demerger|de-merger|rights|arrangement|amalgamation|merger|consolidation|reduction", re.I)

LISTS = {
    "Nifty Auto": "ind_niftyautolist.csv",
    "Nifty Bank": "ind_niftybanklist.csv",
    "Nifty Energy": "ind_niftyenergylist.csv",
    "Nifty FMCG": "ind_niftyfmcglist.csv",
    "Nifty IT": "ind_niftyitlist.csv",
    "Nifty Media": "ind_niftymedialist.csv",
    "Nifty Metal": "ind_niftymetallist.csv",
    "Nifty Pharma": "ind_niftypharmalist.csv",
    "Nifty PSU Bank": "ind_niftypsubanklist.csv",
    "Nifty Realty": "ind_niftyrealtylist.csv",
    "Nifty Private Bank": "ind_nifty_privatebanklist.csv",
    "Nifty Oil & Gas": "ind_niftyoilgaslist.csv",
    "Nifty Consumer Durables": "ind_niftyconsumerdurableslist.csv",
    "Nifty Consumer Services": "ind_niftyConsumerServices_list.csv",
    "Nifty Capital Goods": "ind_niftyCapitalGoods_list.csv",
    "Nifty Telecommunications": "ind_niftyTelecommunications_list.csv",
    "Nifty Chemicals": "ind_niftyChemicals_list.csv",
    "Nifty Cement": "ind_NiftyCement_list.csv",
    "Nifty Power": "ind_niftyPower_list.csv",
    "Nifty Construction": "ind_niftyConstruction_list.csv",
    "Nifty Retail": "ind_niftyRetail_list.csv",
    "Nifty Insurance": "ind_niftyInsurance_list.csv",
    "Nifty NBFC": "ind_niftyNBFC_list.csv",
    "Nifty Housing Finance": "ind_niftyHousingFinance_list.csv",
    "Nifty Hospitals": "ind_niftyHospitals_list.csv",
    "Nifty Sugar & Ethanol": "ind_niftySugarEthanol_list.csv",
    "Nifty Small Finance Banks & Microfinance Institutions": "ind_niftySFBsMfis_list.csv",
    "Nifty Capital Markets": "ind_niftyCapitalMarkets_list.csv",
    "Nifty India Defence": "ind_niftyindiadefence_list.csv",
    "Nifty India Railways PSU": "ind_niftyIndiaRailwaysPSU_list.csv",
    "Nifty EV & New Age Automotive": "ind_niftyEv_NewAgeAutomotive_list.csv",
    "Nifty India Digital": "ind_niftyindiadigital_list.csv",
    "Nifty India Internet": "ind_niftyIndiaInternet_list.csv",
    "Nifty India Tourism": "ind_niftyindiatourism_list.csv",
    "Nifty Rural": "ind_niftyRural_list.csv",
    "Nifty Transportation & Logistics": "ind_niftytransportationandlogistics_list.csv",
    "Nifty India Manufacturing": "ind_niftyindiamanufacturing_list.csv",
    "Nifty Infrastructure": "ind_niftyinfralist.csv",
    "Nifty CPSE": "ind_niftycpselist.csv",
    "Nifty Commodities": "ind_niftycommoditieslist.csv",
    "Nifty India Consumption": "ind_niftyconsumptionlist.csv",
    "Nifty AI Catalysts": "ind_niftyAICatalystslist.csv",
    "Nifty REITs & InvITs": "ind_niftyREITs_InvITs_list.csv",
    "Nifty Financial Services": "ind_niftyfinancelist.csv",
    "Nifty Services Sector": "ind_niftyservicelist.csv",
    "Nifty Healthcare Index": "ind_niftyhealthcarelist.csv",
}

# Where stocks from merged indices go, by the industry in NSE's own lists
HOME = {
    "Automobile and Auto Components": "Nifty Auto",
    "Capital Goods": "Nifty Capital Goods",
    "Chemicals": "Nifty Chemicals",
    "Construction": "Nifty Infrastructure",
    "Construction Materials": "Nifty Cement",
    "Consumer Durables": "Nifty Consumer Durables",
    "Consumer Services": "Nifty Services Sector",
    "Fast Moving Consumer Goods": "Nifty FMCG",
    "Financial Services": "Nifty Financial Services",
    "Healthcare": "Nifty Pharma",
    "Information Technology": "Nifty IT",
    "Media Entertainment & Publication": "Nifty Services Sector",
    "Metals & Mining": "Nifty Metal",
    "Oil Gas & Consumable Fuels": "Nifty Energy",
    "Power": "Nifty Energy",
    "Realty": "Nifty Realty",
    "Services": "Nifty Services Sector",
    "Telecommunication": "Nifty Services Sector",
    "Textiles": "Nifty India Consumption",
}


def get(url):
    request = urllib.request.Request(url, headers={"User-Agent": "sector-leaderboard/1.0"})
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(request, timeout=30) as reply:
                return reply.read()
        except urllib.error.HTTPError:
            raise
        except OSError:
            if attempt == 2:
                raise


def members(index):
    """Return {symbol: (company name, industry)} for one index."""
    error = None
    for site in LIST_SITES:
        try:
            text = get(site + LISTS[index]).decode("utf-8-sig")
        except OSError as e:
            error = e
            continue
        if text.startswith("Company Name"):
            return {r["Symbol"].strip(): (re.sub(r"\s+(Ltd\.?|Limited)$", "", r["Company Name"].strip()),
                                          r["Industry"].strip())
                    for r in csv.DictReader(io.StringIO(text))}
    raise RuntimeError(f"No stock list for {index}: {error}")


def prices(day):
    """Return {symbol: close} for one trading day."""
    with zipfile.ZipFile(io.BytesIO(get(PRICES.format(day)))) as z, z.open(z.namelist()[0]) as f:
        return {r["TckrSymb"]: float(r["ClsPric"]) for r in csv.DictReader(io.TextIOWrapper(f))
                if r["SctySrs"] in SERIES and float(r["ClsPric"] or 0) > 0}


def factor(actions, start, latest):
    """What to multiply the start price by, or None if it can't be corrected."""
    total = 1
    for a in actions:
        if not str(start) < a["exDate"] <= str(latest):
            continue
        if a["actionType"] in ("SPLIT", "BONUS"):
            if not a.get("adjustmentFactor"):
                return None
            total *= a["adjustmentFactor"]
        elif a["actionType"] != "DIVIDEND" and UNADJUSTABLE.search(a["purpose"]):
            return None
    return total


def fetch(connect, sectors, latest, starts):
    """Return the page's stock data.

    connect() opens an NSE client. sectors holds the index names shown on the page. starts maps each period to its first day.
    """
    with ThreadPoolExecutor(WORKERS) as pool:
        lists = dict(zip(LISTS, pool.map(members, LISTS)))
        days = [latest, *starts.values()]
        closes = dict(zip(days, pool.map(prices, days)))
        now = closes[latest]
        names = {s: n for index in lists.values() for s, (n, _) in index.items() if s in now}

        # Every stock is checked, because an unnoticed split looks like a crash.
        symbols, first = sorted(names), min(starts.values())

        def check(part):
            client, found = connect(), {}
            for symbol in part:
                for attempt in (1, 2):
                    try:
                        reply = client.call("get_corporate_actions", symbol=symbol,
                                            fromDate=str(first), toDate=str(latest))
                        if not reply.get("error") and not reply.get("warning"):
                            found[symbol] = reply["actions"]
                            break
                    except (OSError, RuntimeError, ValueError, KeyError):
                        pass
            return found

        actions = {}
        for found in pool.map(check, [symbols[i::WORKERS] for i in range(WORKERS)]):
            actions.update(found)

    unchecked = len(symbols) - len(actions)
    print(f"stocks: {len(symbols)} found, {unchecked} left out because their splits could not be checked")
    if unchecked > len(symbols) * 0.1:
        raise RuntimeError("Too many stocks could not be checked for splits")

    moves = {}
    for symbol, events in actions.items():
        row = [names[symbol]]
        for start in starts.values():
            before, f = closes[start].get(symbol), factor(events, start, latest)
            row.append(round((now[symbol] / (before * f) - 1) * 100, 2) if before and f else None)
        moves[symbol] = row

    groups = {}
    for index, stocks in lists.items():
        missing = [s for s in stocks if s not in now]
        if missing:
            print(f"{index}: not traded on {latest}: {', '.join(missing)}")
        if len(missing) > len(stocks) * 0.1:
            print(f"{index}: list looks out of date, so it is not used")
            continue
        for symbol, (_, industry) in stocks.items():
            home = index if index in sectors else HOME.get(industry)
            if not home:
                print(f"{symbol}: no sector for industry {industry!r}")
            elif symbol in moves:
                groups.setdefault(home, {})[symbol] = True
    return moves, {index: list(groups[index]) for index in sectors if index in groups}
