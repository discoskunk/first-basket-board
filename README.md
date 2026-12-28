# First basket board

Builds the daily tip-off sheet, applies the rule, and pulls first-basket odds. Output: `site/index.html`.

## Run it automatically with odds (GitHub, free)

1. Get a free key at https://the-odds-api.com (500 credits a month).
2. Create a **public** GitHub repository and upload everything in this folder, including the hidden `.github` folder. The page will be public. Your key will not.
3. Settings > Secrets and variables > Actions > New repository secret. Name it `ODDS_API_KEY` and paste the key.
4. Settings > Pages > Source: **GitHub Actions**.
5. Actions > First basket board > **Run workflow**.

It then runs at 8:30 AM and 3:30 PM Central. GitHub can start scheduled runs late.

## Run it on your own computer

    pip install -r requirements.txt
    export ODDS_API_KEY=your-key        (Windows PowerShell: $env:ODDS_API_KEY="your-key")
    python run.py

Then open `site/index.html`.

## Choose your sportsbooks

Edit `config.json`. It is set to your books:

- Free plan, pulled now: `fliff` `novig` `bovada` `kalshi` `polymarket_us`
- Paid plans only: `rebet` `courtside`. Set `paid_plan` to `true` after upgrading.
- Not covered for US prices: Betr (the service's Betr feed is Australian) and Sleeper. Type those prices on the board.

You can add others such as `draftkings`, `fanduel` or `betmgm` to `books`. Up to 10 books costs at most 1 credit per game per run, about 450 a month at two runs a day. 11 to 20 costs double.

Not every book posts first-basket prices for every game.

## Where the data comes from

- Play-by-play, box scores and schedule: sportsdataverse releases on GitHub (ESPN data), updated each morning.
- Lineups: RotoWire's lineup page. If it can't be read, each team's last starters are used and the page says so.
- Odds: The Odds API, `player_first_basket` market.

## Files

`engine.py` the data and the rule. `run.py` the daily build. `backtest.py` replays the rule (`python backtest.py`). `template.html` the page.
