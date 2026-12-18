const searchInput = document.querySelector('#search');
const venueSelect = document.querySelector('#venue');
const yearSelect = document.querySelector('#year');
const list = document.querySelector('#papers');
const status = document.querySelector('#status');
const showMore = document.querySelector('#show-more');
const resultCount = document.querySelector('#result-count');
const updatedAt = document.querySelector('#updated-at');
let catalog;
let visible = 40;

function option(value, label) {
  const item = document.createElement('option');
  item.value = value;
  item.textContent = label;
  return item;
}

function paperRow(paper) {
  const row = document.createElement('li');
  row.className = 'paper-row';
  const meta = document.createElement('div');
  meta.className = 'paper-meta';
  const venue = document.createElement('span');
  venue.textContent = catalog.venues.find(item => item.id === paper.venue)?.name || paper.venue;
  const year = document.createElement('span');
  year.textContent = paper.year;
  meta.append(venue, year);

  const body = document.createElement('div');
  const heading = document.createElement('h3');
  heading.className = 'paper-title';
  const title = document.createElement('a');
  title.href = paper.url;
  title.target = '_blank';
  title.rel = 'noopener noreferrer';
  title.textContent = paper.title;
  heading.append(title);
  const authors = document.createElement('p');
  authors.className = 'paper-authors';
  authors.textContent = paper.authors.length ? paper.authors.join(', ') : '作者信息暂缺';
  body.append(heading, authors);

  const link = document.createElement('a');
  link.className = 'paper-link';
  link.href = paper.url;
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  link.textContent = paper.link_type === 'official' ? '官方详情 ↗' : paper.link_type === 'publisher' ? '论文详情 ↗' : 'DBLP 详情 ↗';
  link.setAttribute('aria-label', `${link.textContent}：${paper.title}`);
  row.append(meta, body, link);
  return row;
}

function render() {
  if (!catalog) return;
  const query = searchInput.value.trim().toLocaleLowerCase();
  const filtered = catalog.papers.filter(paper =>
    (!venueSelect.value || paper.venue === venueSelect.value) &&
    (!yearSelect.value || String(paper.year) === yearSelect.value) &&
    (!query || `${paper.title} ${paper.authors.join(' ')}`.toLocaleLowerCase().includes(query))
  );
  resultCount.textContent = `${filtered.length.toLocaleString('zh-CN')} 篇论文`;
  status.hidden = filtered.length > 0;
  status.textContent = filtered.length ? '' : '没有找到符合条件的论文。请调整搜索词或筛选条件。';
  list.replaceChildren(...filtered.slice(0, visible).map(paperRow));
  showMore.hidden = visible >= filtered.length;
}

async function loadCatalog() {
  try {
    const response = await fetch('./data.json');
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    catalog = await response.json();
    if (!Array.isArray(catalog.papers) || !Array.isArray(catalog.venues) || !Array.isArray(catalog.years)) throw new Error('Invalid catalog');
    for (const venue of catalog.venues) venueSelect.append(option(venue.id, venue.name));
    for (const year of catalog.years) yearSelect.append(option(year, year));
    document.querySelector('#paper-count').textContent = catalog.papers.length.toLocaleString('zh-CN');
    updatedAt.textContent = `更新于 ${new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(catalog.updated_at))}`;
    render();
  } catch (error) {
    resultCount.textContent = '索引暂不可用';
    status.hidden = false;
    status.textContent = '论文数据加载失败，请稍后重试。';
    console.error('Catalog load failed', error);
  }
}

for (const control of [searchInput, venueSelect, yearSelect]) {
  control.addEventListener(control === searchInput ? 'input' : 'change', () => {
    if (control !== searchInput) control.classList.toggle('is-active', Boolean(control.value));
    visible = 40;
    render();
  });
}
showMore.addEventListener('click', () => { visible += 40; render(); });
loadCatalog();
