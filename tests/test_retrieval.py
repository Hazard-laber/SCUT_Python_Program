"""Run with python -m unittest discover -s tests -v."""
import os
import unittest
from datetime import date
from unittest.mock import patch

from bs4 import BeautifulSoup

from src.query_understanding import parse_query
from src.search import SearchEngine, get_engine
from src.web.app import app


class RetrievalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = get_engine()
        cls.client = app.test_client()

    def api(self, q, **kwargs):
        response = self.client.get('/api/search', query_string=dict(q=q, **kwargs))
        self.assertEqual(response.status_code, 200)
        return response.get_json()

    def test_recency(self):
        for q in ('latest news', 'recent international cooperation',
                  'recently published news about artificial intelligence',
                  'What are the latest research achievements at SCUT?'):
            data = self.api(q, sort='relevance')
            self.assertEqual(data['sort'], 'date')
            dates = [r['date'] for r in data['results']]
            self.assertGreater(len(dates), 1)
            self.assertEqual(dates, sorted(dates, reverse=True))
            self.assertEqual(dates, [r.date for r in self.engine.search(q, len(dates))])
            doc = BeautifulSoup(self.client.get('/search', query_string={'q': q}).data, 'html.parser')
            self.assertEqual(list(doc.select_one('#result-count').stripped_strings),
                             [q, f"{data['total']} results", f"Page 1 of {data['pages']}"])
            self.assertFalse(doc.select('.rank'))

    def test_research_publications(self):
        q = 'What are the latest research achievements at SCUT?'
        rows = self.api(q)['results']
        # Publication in the headline, deployed technology, publication in the body.
        self.assertEqual([r['article_id'] for r in rows[:3]],
                         ['c640a61053', 'c640a61037', 'c640a61024'])
        self.assertIn('published', rows[2]['snippet'].lower())
        ids = {r['article_id'] for r in rows}
        self.assertFalse(ids & {'c640a61036', 'c640a60649', 'c640a60608'})
        limited = self.api('latest research findings', date_to='2026-11-10')
        self.assertEqual(limited['results'][0]['article_id'], 'c640a61024')
        from src.search import general_research_query, tokenize
        self.assertFalse(general_research_query(set(tokenize('AI research achievements'))))

    def test_calendar_browse(self):
        docs = self.engine._snapshot.articles
        for query, prefix in [('2025', '2025'), ('news in 2025', '2025'),
                              ('November 2026', '2026-11'), ('2027', '2027')]:
            expected = {d.article_id for d in docs if d.date and d.date.startswith(prefix)}
            for mode in ('hybrid', 'bm25', 'sbert'):
                first = self.api(query, mode=mode)
                self.assertTrue(first['date_only'])
                rows = list(first['results'])
                for page in range(2, first['pages'] + 1):
                    rows.extend(self.api(query, mode=mode, page=page)['results'])
                self.assertEqual(len(rows), len(expected))
                self.assertEqual({r['article_id'] for r in rows}, expected)
                dates = [r['date'] for r in rows]
                self.assertEqual(dates, sorted(dates, reverse=True))
        self.assertEqual(self.api('2027')['empty_reason'], 'no_match_in_range')
        self.assertEqual(self.api('2025', date_from='2026-01-01')['total'], 0)
        self.assertEqual(self.api('')['total'], 0)
        page = self.client.get('/search?q=2025').get_data(as_text=True)
        self.assertIn('Page 1 of', page)
        self.assertNotIn('Hybrid score', page)
        self.assertNotIn('No matching stories', page)

    def test_keyword_coverage(self):
        import re
        for q, pattern in [('AI', r'\bAI\b|artificial intelligence'),
                           ('research', r'\bresearch\b'),
                           ('research paper', r'(?s)(?=.*\bresearch\b)(?=.*\bpapers?\b)')]:
            expected = {d.article_id for d in self.engine._snapshot.articles
                        if re.search(pattern, d.title + ' ' + d.content, re.I)}
            for mode in ('hybrid', 'bm25'):
                ids = {r.article_id for r in self.engine.search(q, 119, mode)}
                self.assertTrue(expected)
                self.assertFalse(expected - ids)

    def test_dates(self):
        for q in ('2025 AI', 'AI news for 2025', 'AI in 2025', 'AI during 2025'):
            result = self.api(q)
            self.assertTrue(result['total'])
            self.assertTrue(all(r['date'].startswith('2025') for r in result['results']))
        self.assertTrue(self.api('2025 AI', date_from='2026-01-01')['date_conflict'])

    @patch('src.query_understanding.beijing_today', return_value=date(2024, 8, 31))
    def test_relative(self, _):
        self.assertEqual(parse_query('past six months research').date_from, '2024-02-29')
        self.assertEqual(parse_query('last month research').date_to, '2024-07-31')
        self.assertEqual(parse_query('before 2025 AI').date_to, '2024-12-31')

    def test_negation(self):
        self.assertFalse(parse_query('not only AI but also robotics').excludes)
        for wording in ('not', 'that does not involve', 'excluding', 'unrelated to', 'without'):
            result = self.engine.search('research ' + wording + ' AI', 119)
            self.assertTrue(result)
            ids = {r.article_id for r in result}
            for d in self.engine._snapshot.articles:
                if d.article_id in ids:
                    self.assertNotRegex(d.title+' '+d.content, r'(?i)\bAI\b|artificial intelligence')

    def test_spelling(self):
        self.assertEqual(self.api('scholrship')['suggestion'], 'scholarship')
        self.assertEqual(self.api('osteoarthrits')['suggestion'], 'osteoarthritis')
        self.assertIsNone(self.api('How can we treat painful knees?')['suggestion'])

    def test_no_answer(self):
        for mode in ('hybrid', 'sbert', 'bm25', 'lsa'):
            for q in ('What are the tuition fees and application deadline for the 2027 SCUT MBA programme?',
                      'Find a report about a SCUT campus visit by an astronaut who walked on the Moon.'):
                self.assertEqual(self.api(q, mode=mode)['total'], 0)

    def test_polysemy_and_noise(self):
        for q, wrong in [('A shot at winning a gold medal', 'c640a61024'), ('robotics', 'c640a60178')]:
            self.assertNotIn(wrong, [r.article_id for r in self.engine.search(q)])

    def test_semantic(self):
        if not self.engine.stats()['sbert_enabled']:
            self.skipTest('run python -m src.semantic first')
        for q, target in [
            ('Which university joined a worldwide UN network for artificial intelligence?','61054'),
            ('What did the engineering students do with the gold they won at the world games?','61026'),
            ('Can leftover sludge be turned into a greener alternative for construction?','60789'),
            ('What new material helps worn cartilage glide smoothly?','61024'),
            ('Where did the school leader travel to promote cross border ties with Hong Kong?','61039'),
            ('Who excelled at speaking English in a nationwide competition?','61055'),
            ('How could computers predict suddenly developing droughts?','60178'),
            ('How do robots monitor aquatic environments?','59763'),
        ]:
            with self.subTest(query=q):
                self.assertIn('c640a'+target, [r.article_id for r in self.engine.search(q, 5)])
        self.assertGreater(self.api('painful knees', mode='sbert')['results'][0]['score_sbert'], 0)

    def test_fallback(self):
        with patch.dict(os.environ, SCUT_SBERT='0'):
            engine = SearchEngine()
            self.assertFalse(engine.stats()['sbert_enabled'])
            self.assertTrue(engine.search('research'))

    def test_web_modes(self):
        if not self.engine.stats()['sbert_enabled']:
            self.skipTest('run python -m src.semantic first')
        def page(url):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            return BeautifulSoup(response.data, 'html.parser')
        doc = page('/search?q=research&date_from=2024-01-01')
        self.assertNotIn('LSA', doc.get_text())
        self.assertIn('Sentence-BERT', doc.select_one('.score-sub').get_text())
        tabs = doc.select('a.tab')
        self.assertEqual([tab.strong.text for tab in tabs], ['Hybrid', 'BM25', 'Sentence-BERT'])
        for path in ('/', '/stats', '/search?q=research', '/article/c640a61024', '/404'):
            self.assertNotRegex(self.client.get(path).get_data(as_text=True), '[·•]')
        for tab, key in zip(tabs, ('hybrid', 'bm25', 'sbert')):
            self.assertIn('mode='+key, tab['href'])
            view = page(tab['href'])
            self.assertIn('mode='+key, view.select_one('.tab.active')['href'])
            article = view.select_one('.story-title a')['href']
            self.assertIn('mode='+key, article)
            self.assertIn('date_from=2024-01-01', article)
            for link in view.select('a.page-btn'):
                self.assertIn('mode='+key, link['href'])
        self.assertIn('30% BM25 + 70% Sentence-BERT', page('/stats').get_text())
        self.assertEqual(self.api('research', mode='lsa')['mode'], 'lsa')

    def test_routes(self):
        for path in ('/', '/search?q=research', '/stats', '/article/c640a61024', '/healthz'):
            self.assertEqual(self.client.get(path).status_code, 200)
