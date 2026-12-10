import json
import unittest
import unittest.mock
from urllib.error import HTTPError

import twarchive as tw


CDX_BODY = json.dumps([
    ['timestamp', 'original', 'statuscode'],
    ['20160321000000', 'https://twitter.com/jack/status/20', '200'],
    ['20170321000000', 'https://twitter.com/jack/status/20', '200'],
    ['20180321000000', 'https://twitter.com/jack/status/30?lang=en', '200'],
    ['20190101000000', 'https://twitter.com/jack/status', '200'],
])


CDX_EMPTY = json.dumps([['timestamp', 'original', 'statuscode']])


def cdx_opener():
    return fake_opener({'twitter.com%2Fjack': FakeResponse(CDX_BODY),
                        'x.com%2Fjack': FakeResponse(CDX_EMPTY)})


class FakeResponse:
    def __init__(self, body, status=200):
        self.status = status
        self._body = body.encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def fake_opener(routes):
    calls = []

    def opener(req, timeout=None):
        url = req.full_url if hasattr(req, 'full_url') else req
        calls.append(url)
        for needle, reply in routes.items():
            if needle in url:
                if isinstance(reply, Exception):
                    raise reply
                return reply
        raise AssertionError('unexpected url: ' + url)

    opener.calls = calls
    return opener


class Validation(unittest.TestCase):
    def test_handle(self):
        self.assertEqual(tw.clean_handle('@jack'), 'jack')
        self.assertEqual(tw.clean_handle('0xFalah_'), '0xFalah_')

    def test_bad_handle(self):
        for bad in ['', 'a b', 'x' * 16, 'jack!', '@@jack']:
            with self.subTest(bad=bad):
                with self.assertRaises(tw.TwarchiveError):
                    tw.clean_handle(bad)

    def test_dates(self):
        self.assertEqual(tw.parse_date('2022-01-05'), '20220105')
        self.assertEqual(tw.parse_date('2022/02/09'), '20220209')

    def test_bad_dates(self):
        for bad in ['2022-13-01', '2022.01.05', 'tomorrow', '2022-1']:
            with self.subTest(bad=bad):
                with self.assertRaises(tw.TwarchiveError):
                    tw.parse_date(bad)


class Archive(unittest.TestCase):
    def test_grouping(self):
        opener = cdx_opener()
        tweets = tw.archived_tweets('jack', opener=opener)
        self.assertEqual([t['id'] for t in tweets], ['20', '30'])
        self.assertEqual(tweets[0]['captures'], 2)
        self.assertEqual(tweets[0]['first'], '20160321000000')
        self.assertEqual(tweets[0]['last'], '20170321000000')
        self.assertTrue(tweets[0]['archive_url'].startswith('https://web.archive.org/web/20160321000000/'))
        self.assertEqual(tweets[0]['availability'], '-')
        self.assertEqual(len(opener.calls), 2)

    def test_date_params(self):
        opener = cdx_opener()
        tw.archived_tweets('jack', '20200101', '20201231', opener=opener)
        self.assertIn('from=20200101', opener.calls[0])
        self.assertIn('to=20201231', opener.calls[0])

    def test_empty(self):
        opener = fake_opener({'cdx': FakeResponse(CDX_EMPTY)})
        self.assertEqual(tw.archived_tweets('jack', opener=opener), [])

    @unittest.mock.patch('twarchive.time.sleep')
    def test_bad_json_retried_once(self, _sleep):
        opener = fake_opener({'cdx': FakeResponse('<html>offline</html>')})
        with self.assertRaises(tw.TwarchiveError):
            tw.archived_tweets('jack', opener=opener)
        self.assertEqual(len(opener.calls), 2)  # one retry, then the error stops the run

    def test_cdx_error_status(self):
        opener = fake_opener({'cdx': FakeResponse('', 503)})
        with self.assertRaises(tw.TwarchiveError):
            tw.archived_tweets('jack', opener=opener)

    import unittest.mock as _mock
    @_mock.patch('twarchive.time.sleep')
    def test_server_error_retried(self, _sleep):
        calls = []
        def opener(req, timeout=None):
            calls.append(req.full_url)
            if len(calls) < 3:
                raise HTTPError(req.full_url, 503, 'Unavailable', None, None)
            return FakeResponse(CDX_BODY)
        tweets = tw.archived_tweets('jack', opener=opener)
        self.assertEqual(len(tweets), 2)
        self.assertTrue(len(calls) >= 3)

    def test_not_found_not_retried(self):
        def opener(req, timeout=None):
            raise HTTPError(req.full_url, 404, 'Not Found', None, None)
        with self.assertRaises(tw.TwarchiveError):
            tw.archived_tweets('jack', opener=opener)


class Availability(unittest.TestCase):
    def setUp(self):
        self.tweets = [{'id': '20', 'first': '20160321000000', 'last': '20160321000000',
                        'captures': 1, 'original': 'https://twitter.com/jack/status/20',
                        'archive_url': 'https://web.archive.org/web/20160321000000/https://twitter.com/jack/status/20',
                        'first_date': '2016-03-21', 'availability': '-'},
                       {'id': '30', 'first': '20180321000000', 'last': '20180321000000',
                        'captures': 1, 'original': 'https://twitter.com/jack/status/30',
                        'archive_url': 'https://web.archive.org/web/20180321000000/https://twitter.com/jack/status/30',
                        'first_date': '2018-03-21', 'availability': '-'}]

    def test_online_and_unavailable(self):
        from urllib.parse import unquote
        def opener(req, timeout=None):
            if 'status/20' in unquote(req.full_url):
                return FakeResponse('{}')
            raise HTTPError(req.full_url, 404, 'Not Found', None, None)
        checked = tw.check_availability('jack', self.tweets, delay=0, opener=opener)
        self.assertEqual(checked, 2)
        self.assertEqual(self.tweets[0]['availability'], 'online')
        self.assertEqual(self.tweets[1]['availability'], 'unavailable')

    def test_unknown_on_other_status(self):
        def opener(req, timeout=None):
            raise HTTPError(req.full_url, 403, 'Forbidden', None, None)
        tw.check_availability('jack', self.tweets, delay=0, opener=opener)
        self.assertEqual([t['availability'] for t in self.tweets], ['unknown', 'unknown'])

    def test_max_checks(self):
        opener = fake_opener({'oembed': FakeResponse('{}')})
        checked = tw.check_availability('jack', self.tweets, max_checks=1, delay=0, opener=opener)
        self.assertEqual(checked, 1)
        self.assertEqual(self.tweets[1]['availability'], '-')


class Output(unittest.TestCase):
    def test_text(self):
        opener = cdx_opener()
        tweets = tw.archived_tweets('jack', opener=opener)
        out = tw.render_text('jack', tweets, 0)
        self.assertIn('2 unique tweets', out)
        self.assertIn('2016-03-21', out)
        self.assertNotIn('online', out.split('\n')[0])

    def test_csv(self):
        opener = cdx_opener()
        tweets = tw.archived_tweets('jack', opener=opener)
        rows = tw.render_csv(tweets).strip().splitlines()
        self.assertEqual(rows[0], 'tweet_id,first_capture,captures,availability,archive_url')
        self.assertEqual(len(rows), 3)


class Cli(unittest.TestCase):
    def test_end_to_end_json(self):
        opener = cdx_opener()
        import unittest.mock as mock
        with mock.patch('twarchive.urlopen', opener):
            import io, contextlib
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = tw.main(['-u', 'jack', '--json'])
        self.assertEqual(code, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data['handle'], 'jack')
        self.assertEqual(len(data['tweets']), 2)
        self.assertEqual(data['checked'], 0)

    def test_from_after_to(self):
        self.assertEqual(tw.main(['-u', 'jack', '-from', '2022-02-01', '-to', '2022-01-01']), 2)

    def test_bad_output_extension(self):
        opener = cdx_opener()
        import unittest.mock as mock
        with mock.patch('twarchive.urlopen', opener):
            self.assertEqual(tw.main(['-u', 'jack', '-o', 'out.txt']), 2)


if __name__ == '__main__':
    unittest.main()
