// Run with node --test tests/test_ui.cjs. No browser or npm packages required.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');
const code = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)]
    .map(match => match[1]).find(script => script.includes('function formatSynthesisWithCitations'));
const ui = vm.createContext({ window: { addEventListener() {} } });
vm.runInContext(code, ui);
const rows = [
    { statute: 'Evidence Act, 2011', section_number: '84' },
    { statute: 'Labour Act, 1971', section_number: '11' }
];
const format = (text, results = rows) => ui.formatSynthesisWithCitations(text, results);

test('links only unique section matches and checks explicit titles and years', () => {
    assert.match(format('Section 11 of the Labour Act'), /data-result="1"/);
    assert.match(format('Section 84 of the Evidence Act 2011'), /data-result="0"/);
    assert.match(format('Section 11'), /data-result="1"/);
    for (const text of ['Section 999', 'Section 84(2)', 'Section 84 of the Labour Act',
                        'Section 84 of the Evidence Act 1900', 'Section 11 under an unknown instrument']) {
        assert.doesNotMatch(format(text), /<button/);
    }
    assert.doesNotMatch(format('Section 84', []), /<button/);
    assert.doesNotMatch(format('Section 84', [rows[0], rows[0]]), /<button/);
    assert.match(format('Section 999 and Section 11'), /Section 999 and <button[^>]*data-result="1"/);
});

test('treats text and stored history as data', () => {
    const marker = 'Example <b> " & \'';
    const list = {};
    ui.document = { getElementById: id => id === 'historyList' ? list : null };
    ui.localStorage = { getItem: () => JSON.stringify([marker, null, {}]) };
    ui.renderHistoryUI();
    for (const markup of [list.innerHTML, format(marker)]) {
        assert.match(markup, /&lt;b&gt; &quot; &amp; &#39;/);
        assert.doesNotMatch(markup, /onclick=|<b>/);
    }
    assert.match(list.innerHTML, /data-history="0"/);
    assert.doesNotMatch(list.innerHTML, /data-history="1"/);
    ui.localStorage.getItem = () => 'invalid JSON';
    ui.renderHistoryUI();
    assert.match(list.innerHTML, /No search history/);
});
