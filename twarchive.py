#!/usr/bin/env python3
"""List a public X/Twitter account's tweets captured by the Wayback Machine, and check which ones are still online. Read-only OSINT helper, not proof of deletion."""

import argparse
import csv
import io
import json
import re
import sys
import time
from datetime import date
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

CDX = 'https://web.archive.org/cdx/search/cdx'
OEMBED = 'https://publish.twitter.com/oembed'
HOSTS = ('twitter.com', 'x.com')
HANDLE = re.compile(r'^[A-Za-z0-9_]{1,15}$')
STATUS = re.compile(r'/status(?:es)?/(\d+)(?:[/?#]|$)')
MAX_ROWS = 200000
MAX_TWEETS = 50000
CHECK_DELAY = 0.5
TIMEOUT = 60
RETRIES = 4
USER_AGENT = 'twarchive/1.0 (https://github.com/id-er2/twarchive)'


class TwarchiveError(ValueError):
    pass


def clean_handle(value):
    handle = (value or '').strip()
    if handle.startswith('@'):
        handle = handle[1:]
    if not HANDLE.match(handle):
        raise TwarchiveError('Handle must be 1-15 letters, digits or underscores')
    return handle


def parse_date(value):
    try:
        parts = re.split(r'[-/]', value.strip())
        if len(parts) != 3:
            raise ValueError
        year, month, day = (int(p) for p in parts)
        return date(year, month, day).strftime('%Y%m%d')
    except (ValueError, AttributeError):
        raise TwarchiveError('Dates must look like 2022-01-05 or 2022/01/05')


def fetch(url, opener=None):
    opener = opener or urlopen
    # Returns (status, body text). 4xx/5xx come back as (code, '') instead of raising.
    delay = 3
    for attempt in range(RETRIES):
        try:
            req = Request(url, headers={'User-Agent': USER_AGENT})
            with opener(req, timeout=TIMEOUT) as res:
                return res.status, res.read().decode('utf-8', 'replace')
        except HTTPError as e:
            # 5xx and 429 are usually the Archive having a moment; back off and retry.
            if e.code < 500 and e.code != 429:
                return e.code, ''
            if attempt == RETRIES - 1:
                return e.code, ''
            time.sleep(delay)
            delay *= 3
        except (URLError, TimeoutError, OSError) as e:
            if attempt == RETRIES - 1:
                raise TwarchiveError(f'Could not reach {url.split("?")[0]}: {e.reason if hasattr(e, "reason") else e}')
            time.sleep(delay)
            delay *= 3


def fetch_json(url, opener=None):
    status, body = fetch(url, opener)
    if status != 200:
        raise TwarchiveError(f'Unexpected HTTP {status} from {url.split("?")[0]}')
    try:
        return json.loads(body)
    except ValueError:
        # The CDX server sometimes answers 200 with an empty or HTML body. Treat as a hiccup and retry once.
        status, body = fetch(url, opener)
        try:
            return json.loads(body)
        except ValueError:
            raise TwarchiveError('The Wayback CDX server returned a non-JSON answer; try again later')


def archived_tweets(handle, frm=None, to=None, opener=None):
    # One CDX query per host, then group captures by tweet id.
    tweets = {}
    rows = 0
    for host in HOSTS:
        params = {'url': f'{host}/{handle}/status/*', 'output': 'json',
                  'fl': 'timestamp,original,statuscode', 'filter': 'statuscode:200'}
        if frm:
            params['from'] = frm
        if to:
            params['to'] = to
        data = fetch_json(f'{CDX}?{urlencode(params)}', opener)
        if not isinstance(data, list):
            raise TwarchiveError('Unexpected CDX answer shape')
        for row in data[1:]:
            rows += 1
            if rows > MAX_ROWS:
                raise TwarchiveError(f'More than {MAX_ROWS} archive rows; narrow the date range')
            if len(row) < 3:
                continue
            ts, original = row[0], row[1]
            m = STATUS.search(original)
            if not m:
                continue
            tid = m.group(1)
            entry = tweets.get(tid)
            if entry is None:
                tweets[tid] = {'id': tid, 'first': ts, 'last': ts, 'captures': 1, 'original': original}
            else:
                entry['captures'] += 1
                if ts < entry['first']:
                    entry['first'], entry['original'] = ts, original
                if ts > entry['last']:
                    entry['last'] = ts
    if len(tweets) > MAX_TWEETS:
        raise TwarchiveError(f'More than {MAX_TWEETS} unique tweets; narrow the date range')
    out = sorted(tweets.values(), key=lambda t: (t['first'], int(t['id'])))
    for t in out:
        t['archive_url'] = f'https://web.archive.org/web/{t["first"]}/{t["original"]}'
        t['first_date'] = f'{t["first"][:4]}-{t["first"][4:6]}-{t["first"][6:8]}'
        t['availability'] = '-'
    return out


def check_availability(handle, tweets, max_checks=500, delay=CHECK_DELAY, opener=None):
    # Asks X's public oEmbed endpoint about each tweet. 200 = online, 404 = unavailable.
    # Unavailable means deleted, withheld, protected or never public; it is not proof of deletion.
    checked = 0
    for t in tweets:
        if max_checks and checked >= max_checks:
            break
        tweet_url = 'https://x.com/%s/status/%s' % (handle, t['id'])
        status, _ = fetch('%s?%s' % (OEMBED, urlencode({'url': tweet_url})), opener)
        t['availability'] = 'online' if status == 200 else 'unavailable' if status == 404 else 'unknown'
        checked += 1
        if delay:
            time.sleep(delay)
    return checked


def render_text(handle, tweets, checked):
    lines = []
    online = sum(1 for t in tweets if t['availability'] == 'online')
    unavailable = sum(1 for t in tweets if t['availability'] == 'unavailable')
    lines.append(f'@{handle}: {len(tweets)} unique tweets in the Wayback Machine')
    if checked:
        lines.append(f'availability checked for {checked}: {online} online, {unavailable} unavailable, {checked - online - unavailable} unknown')
        lines.append('unavailable is not proof of deletion: the tweet may be withheld, protected or never public')
    lines.append('')
    for t in tweets:
        lines.append(f'{t["id"]:>19}  {t["first_date"]}  {t["captures"]:>3} captures  {t["availability"]:>11}  {t["archive_url"]}')
    return '\n'.join(lines) + '\n'


def render_csv(tweets):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(['tweet_id', 'first_capture', 'captures', 'availability', 'archive_url'])
    for t in tweets:
        w.writerow([t['id'], t['first_date'], t['captures'], t['availability'], t['archive_url']])
    return buf.getvalue()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('-u', '--user', required=True, help='X/Twitter handle, with or without @')
    p.add_argument('-from', '--from', '-f', dest='frm', help='only captures on/after this date, e.g. 2022-01-05')
    p.add_argument('-to', '--to', dest='to', help='only captures on/before this date')
    p.add_argument('--check', action='store_true', help='ask X whether each archived tweet is still online (slow)')
    p.add_argument('--max-checks', type=int, default=500, help='cap availability checks (0 = no cap), default 500')
    p.add_argument('--json', action='store_true', help='print JSON instead of text')
    p.add_argument('-o', '--output', help='write the report to a file (.csv or .json by extension)')
    args = p.parse_args(argv)
    try:
        handle = clean_handle(args.user)
        frm = parse_date(args.frm) if args.frm else None
        to = parse_date(args.to) if args.to else None
        if frm and to and frm > to:
            raise TwarchiveError('--from must not be after --to')
        tweets = archived_tweets(handle, frm, to)
        checked = 0
        if args.check:
            checked = check_availability(handle, tweets, max(0, args.max_checks))
        if args.json:
            report = json.dumps({'handle': handle, 'tweets': tweets, 'checked': checked}, indent=2) + '\n'
        else:
            report = render_text(handle, tweets, checked)
        if args.output:
            if args.output.endswith('.csv'):
                payload = render_csv(tweets)
            elif args.output.endswith('.json'):
                payload = json.dumps({'handle': handle, 'tweets': tweets, 'checked': checked}, indent=2) + '\n'
            else:
                raise TwarchiveError('Output file must end in .csv or .json')
            with open(args.output, 'w', encoding='utf-8', newline='') as fh:
                fh.write(payload)
            print(f'wrote {args.output}')
        else:
            sys.stdout.write(report)
        return 0
    except TwarchiveError as e:
        print(f'error: {e}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
