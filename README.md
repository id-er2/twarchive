# twarchive

List the tweets of a public X/Twitter account that the Wayback Machine
has captured, and optionally check which of them are still online.
Python 3.9+, standard library only. Read-only: it talks to the Internet
Archive's CDX API and X's public oEmbed endpoint, nothing else.

## Usage

> **Windows:** type `python` where these examples say `python3`. The Python
> installer puts `python` and `py` on PATH, not `python3`.

```
git clone https://github.com/id-er2/twarchive.git
cd twarchive
python3 twarchive.py -u jack
python3 twarchive.py -u 0xfalah -from 2020-08-30 -to 2020-09-15
python3 twarchive.py -u jack --check --max-checks 50
python3 twarchive.py -u jack -o report.csv
python3 twarchive.py -u jack --json
```

`-from` and `-to` take `YYYY-MM-DD` or `YYYY/MM/DD` and filter which
archive captures count. Without them every capture in the archive is
listed. `-o` writes the report to a `.csv` or `.json` file instead of
printing it.

## What it does

The tool asks the Wayback CDX index for every captured URL under
`twitter.com/<handle>/status/` and `x.com/<handle>/status/`, keeps the
ones with a numeric tweet id, and groups captures per tweet. Each row
of the report shows the tweet id, the date of the first capture, how
many captures exist, and a link that opens the earliest snapshot.

A tweet only appears if the Internet Archive happened to capture it.
Most tweets are never archived, so a missing tweet means "no capture",
not "never posted".

## The availability check

`--check` asks X's public oEmbed endpoint about each archived tweet and
marks it `online`, `unavailable` or `unknown`. Requests are spaced out
(half a second) and capped at 500 tweets unless you pass
`--max-checks 0`.

**`unavailable` is not proof of deletion.** The endpoint answers 404
for deleted tweets, but also for tweets from suspended or protected
accounts, withheld tweets, and ids that were never public. Treat it as
"this tweet cannot be viewed publicly right now" and read the archived
snapshot for the content.

The check depends on an undocumented public endpoint that X can change
or withdraw at any time. If it starts answering everything with an
error, the tool reports `unknown` rather than guessing.

## Notes and limits

- The CDX server is often slow (tens of seconds per query) and
  sometimes answers 503. The tool retries with backoff; if it still
  fails, try again later.
- Accounts with a very large archived history may need `-from`/`-to`
  to stay under the built-in row and tweet caps.
- Old snapshots of twitter.com are server-rendered pages; newer ones
  may need JavaScript to display. That affects what you see when you
  open a snapshot link, not this report.

## Ethics

Archived tweets are public records kept by a third party, but people
delete tweets for a reason. Use this for research, fact-checking and
OSINT work on public figures and data, not to harass someone or to
re-publish content a person chose to remove.

## Exit codes

`0` success, `2` bad input or an upstream error.

## License

MIT
