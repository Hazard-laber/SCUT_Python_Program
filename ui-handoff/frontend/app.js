(() => {
  'use strict';

  const stories = window.previewStories;
  const byId = id => document.getElementById(id);
  const queryInput = byId('query');
  const searchForm = byId('search-form');
  const views = ['home', 'results', 'article', 'statistics'];
  const dateFormatter = new Intl.DateTimeFormat('en-GB', {
    day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC',
  });

  function node(tag, text, className) {
    const element = document.createElement(tag);
    if (text) element.textContent = text;
    if (className) element.className = className;
    return element;
  }

  function link(text, href, className) {
    const anchor = node('a', text, className);
    anchor.href = href;
    return anchor;
  }

  function metadata(story, label = story.topic) {
    const row = node('p', '', 'meta');
    const time = node('time', dateFormatter.format(new Date(story.date + 'T00:00:00Z')));
    time.dateTime = story.date;
    row.append(node('span', label, 'topic'), time);
    return row;
  }

  const articleRoute = story => `#article/${encodeURIComponent(story.id)}`;

  function newsImage(story, className) {
    const image = node('img', '', className);
    image.alt = '';
    if (story.imagePosition) image.style.objectPosition = story.imagePosition;
    image.addEventListener('error', () => { image.hidden = true; }, { once: true });
    image.src = story.image;
    return image;
  }

  function renderHome() {
    const feature = stories.find(story => story.position === 'feature');
    const heading = node('h1', feature.title);
    heading.id = 'feature-title';
    const featureLink = link('', articleRoute(feature), 'story-link feature-link');
    featureLink.setAttribute('aria-labelledby', heading.id);
    if (feature.image) featureLink.append(newsImage(feature, 'feature-photo'));
    featureLink.append(metadata(feature, 'Featured story'), heading);
    byId('featured').append(featureLink);

    for (const position of ['more', 'latest']) {
      const items = stories.filter(story => story.position === position);
      if (position === 'latest') items.sort((a, b) => b.date.localeCompare(a.date));
      const list = byId(`${position}-list`);
      for (const story of items) {
        const rowLink = story.image ? link('', articleRoute(story), 'news-row story-link') : null;
        const row = rowLink || node('article', '', 'news-row');
        const copy = node('div');
        const title = node('h3', '', 'story-title');
        if (rowLink) {
          title.textContent = story.title;
          title.id = 'story-title-' + story.id;
          rowLink.setAttribute('aria-labelledby', title.id);
        } else {
          title.append(link(story.title, articleRoute(story)));
        }
        copy.append(metadata(story), title);
        row.append(copy);
        if (story.image) {
          row.append(newsImage(story, 'thumbnail'));
        }
        list.append(row);
      }
    }
  }

  function score(story, words) {
    const title = story.title.toLowerCase();
    const description = `${story.topic} ${story.summary}`.toLowerCase();
    if (words.some(word => !title.includes(word) && !description.includes(word))) return 0;
    return words.reduce((points, word) => points + (title.includes(word) ? 3 : 1), 0);
  }

  function highlight(element, text, words) {
    const escape = word => word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const escaped = [...new Set(words)].sort((a, b) => b.length - a.length).map(escape);
    const pattern = new RegExp(`(${escaped.join('|')})`, 'gi');
    for (const [index, part] of text.split(pattern).entries()) {
      element.append(index % 2 ? node('mark', part) : document.createTextNode(part));
    }
  }

  function renderResults(query) {
    const words = query.toLowerCase().split(/\s+/u);
    const sortByDate = byId('sort').value === 'date';
    const matches = stories.map(story => ({ story, score: score(story, words) }))
      .filter(match => match.score > 0)
      .sort((a, b) => (sortByDate ? 0 : b.score - a.score) || b.story.date.localeCompare(a.story.date));

    byId('result-count').textContent = `${matches.length} ${matches.length === 1 ? 'match' : 'matches'} for “${query}”`;
    const list = byId('result-list');
    list.replaceChildren();
    if (!matches.length) {
      const empty = node('div', '', 'empty');
      empty.append(node('h2', 'No matching stories'), node('p', 'Try “robotics”, “research” or a shorter query.', 'muted'));
      list.append(empty);
      return;
    }

    for (const { story } of matches) {
      const row = node('article', '', 'result-row');
      const title = node('h2', '', 'story-title');
      const anchor = link('', articleRoute(story));
      const summary = node('p');
      highlight(anchor, story.title, words);
      highlight(summary, story.summary, words);
      title.append(anchor);
      row.append(metadata(story), title, summary);
      list.append(row);
    }
  }

  function renderArticle(story, previousLocation) {
    const body = node('div', '', 'article-body');
    const heading = node('h1', story.title);
    heading.tabIndex = -1;
    const backToResults = previousLocation.startsWith('#results?');
    body.append(
      link(backToResults ? 'Back to results' : 'Browse news', backToResults ? previousLocation : '#home', 'back'),
      metadata(story), heading, node('p', story.summary), link('Read original report', story.url, 'source-link'),
    );
    byId('article').replaceChildren(body);
    return heading;
  }

  function renderStatistics() {
    const totals = new Map();
    for (const story of stories) totals.set(story.topic, (totals.get(story.topic) ?? 0) + 1);
    const max = Math.max(...totals.values());
    for (const [topic, count] of [...totals].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))) {
      const row = node('div', '', 'stat-row');
      const track = node('span', '', 'stat-track');
      const bar = node('span', '', 'stat-bar');
      track.setAttribute('aria-hidden', 'true');
      bar.style.width = `${100 * count / max}%`;
      track.append(bar);
      row.append(node('span', topic), track, node('span', String(count)));
      byId('stats-list').append(row);
    }
  }

  let currentHash = '';
  function renderRoute(focus = false) {
    const hash = window.location.hash;
    const previous = currentHash;
    currentHash = hash;
    let view = 'home';
    let heading;
    if (hash.startsWith('#results?')) {
      const query = new URLSearchParams(hash.slice('#results?'.length)).get('q')?.trim().slice(0, 120);
      if (query) {
        view = 'results';
        queryInput.value = query;
        renderResults(query);
        heading = byId('results-title');
      }
    } else if (hash.startsWith('#article/')) {
      const story = stories.find(story => articleRoute(story) === hash);
      if (story) {
        view = 'article';
        heading = renderArticle(story, previous);
      }
    } else if (hash === '#statistics') {
      view = 'statistics';
      heading = byId('stats-title');
    }

    for (const id of views) byId(id).hidden = id !== view;
    for (const [id, target] of [['nav-home', 'home'], ['nav-statistics', 'statistics']]) {
      const item = byId(id);
      if (view === target) item.setAttribute('aria-current', 'page');
      else item.removeAttribute('aria-current');
    }
    if (view === 'home') queryInput.value = '';
    if (focus && heading) heading.focus();
    if (focus && view === 'home') window.scrollTo(0, 0);
  }

  searchForm.addEventListener('submit', event => {
    event.preventDefault();
    const query = queryInput.value.trim();
    if (!query) { queryInput.value = ''; queryInput.reportValidity(); return; }
    const next = '#results?' + new URLSearchParams({ q: query });
    if (window.location.hash === next) renderRoute(true);
    else window.location.hash = next;
  });
  byId('sort').addEventListener('change', () => renderResults(new URLSearchParams(currentHash.slice('#results?'.length)).get('q') ?? queryInput.value));
  window.addEventListener('hashchange', () => renderRoute(true));

  renderHome();
  renderStatistics();
  renderRoute();
})();
