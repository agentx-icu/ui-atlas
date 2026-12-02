/* Optional browser acceptance. npm install playwright, then node browser_acceptance.cjs INDEX.html. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright');

async function assertFits(page) {
  await page.waitForLoadState('load');
  const layout = await page.evaluate(() => {
    const width = document.documentElement.scrollWidth;
    const sample = width <= innerWidth ? [] : [...document.querySelectorAll('main *')].filter(
      element => element.getBoundingClientRect().right + scrollX > innerWidth + 1,
    ).slice(0, 6).map(element => [element.tagName, element.className, element.textContent.slice(0, 80)]);
    return {width, viewport: innerWidth, stylesheetCount: document.styleSheets.length, sample};
  });
  assert.ok(layout.width <= layout.viewport, `Horizontal overflow at ${page.url()}: ${JSON.stringify(layout)}`);
}

async function verify(indexFile) {
  const index = pathToFileURL(path.resolve(indexFile)).href;
  const browser = await chromium.launch({
    headless: true, ...(process.env.UI_ATLAS_CHROME ? { executablePath: process.env.UI_ATLAS_CHROME } : {}),
  });
  try {
    const viewport = {width: Number(process.env.UI_ATLAS_VIEWPORT || 390), height: 844};
    const context = await browser.newContext({ viewport });
    const page = await context.newPage();
    const problems = [];
    page.on('pageerror', error => problems.push(error.message));
    await page.goto(index);
    assert.match(await page.title(), /应用实拍图册/);
    await page.locator('#query').fill('a-string-unlikely-to-exist');
    await page.getByText('没有匹配场景').waitFor();
    await page.locator('#query').fill('');
    const app = await page.locator('#app-filter option').nth(1).getAttribute('value');
    await page.locator('#app-filter').selectOption(app);
    assert.equal(await page.locator('.app-group:visible').count(), 1);
    await page.locator('#app-filter').selectOption('');
    const cards = await page.locator('.scene-card a').evaluateAll(links => links.map(a => a.getAttribute('href')));
    const results = [];
    const requested = new Set(JSON.parse(process.env.UI_ATLAS_DETAILS || '[]'));
    const selected = requested.size ? cards.filter(href => requested.has(href)) : cards;
    if (requested.size) assert.equal(selected.length, requested.size, 'a requested detail link is missing');
    const sample = process.env.UI_ATLAS_DETAIL_LIMIT ? selected.slice(0, Number(process.env.UI_ATLAS_DETAIL_LIMIT)) : selected;
    await assertFits(page);
    for (const href of sample) {
      await page.locator(`a[href="${href}"]`).click();
      const detail = await page.locator('h1').textContent();
      await assertFits(page);
      const images = await page.getByRole('link', {name: '原图 PNG'}).evaluateAll(links =>
        links.map(a => ({href: a.getAttribute('href'), frame: a.closest('article').id})));
      const seen = [];
      for (const {href: image, frame} of images) {
        await page.locator(`#${frame} figcaption a`).click();
        const size = await page.locator('img').evaluate(img => [img.naturalWidth, img.naturalHeight]);
        assert.ok(size.every(size => size > 0), `broken original ${image}`);
        seen.push({frame, image, size});
        await page.goBack();
      }
      const next = page.getByRole('link', {name: '下一详情'});
      if (await next.count()) {
        const dest = new URL(await next.getAttribute('href'), page.url()).href;
        await next.click();
        assert.equal(page.url(), dest);
        await page.goBack();
      }
      await page.getByRole('link', {name: '返回场景列表'}).click();
      assert.equal(page.url().split('#')[0], index);
      results.push({href, detail, images: seen});
    }
    const entries = ['深入审核', '前后对照'];
    if (await page.getByRole('link', {name: '验收与清理', exact: true}).count()) entries.push('验收与清理');
    for (const entry of entries) {
      await page.getByRole('link', {name: entry, exact: true}).click();
      assert.equal(await page.locator('h1').textContent(), entry);
      await assertFits(page);
      await page.getByRole('link', {name: '返回图册'}).click();
    }
    assert.deepEqual(problems, []);
    console.log(JSON.stringify({index, viewport: [viewport.width,viewport.height], results}, null, 2));
  } finally {
    await browser.close();
  }
}

verify(process.argv[2]).catch(error => { console.error(error); process.exitCode = 1; });
