# Sector leaderboard

Ranks NSE sector and theme indices by return over the latest day, week or month, and shows how many places each one moved since the period before. Tapping a sector shows its five biggest rising and falling stocks.

- `index.html` is the whole page, including its numbers.
- `update.py` fetches the latest closes from NSE's public MCP server and rewrites those numbers.
- `stocks.py` gets each sector's stock list and prices, and corrects them for splits and bonuses.
- `.github/workflows/update.yml` runs it at about 7:37 pm and 10:37 pm IST, Monday to Friday, then publishes the page.

To update now: **Actions → Update leaderboard → Run workflow**.

For learning only, not investment advice. Not made by NSE. Data use is subject to NSE's terms.
