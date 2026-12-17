// Optional browser smoke. Provide Playwright via NODE_PATH, no production dependency.
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { chromium, firefox } = require('playwright');

async function run(name, executablePath) {
  const type = name === 'firefox' ? firefox : chromium;
  const browser = await type.launch({ executablePath, timeout: 15000 });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, reducedMotion: 'no-preference' });
    page.setDefaultTimeout(5500);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    let requests = 0, fail = false;
    await page.route('**/*', route => {
      const { origin, pathname } = new URL(route.request().url());
      if (origin !== 'https://pcl.test') return route.abort();
      if (pathname === '/static/opening.mp4') {
        requests++;
        if (fail) return route.abort();
      }
      if (pathname === '/') {
        // A distinct URL prevents Firefox reusing its decoded video for the error case.
        const html = readFileSync('website/index.html', 'utf8');
        return route.fulfill({ contentType: 'text/html', body: fail
          ? html.replace('/static/opening.mp4?v=crest1', '/static/opening.mp4?broken') : html });
      }
      if (/^\/static\/[\w.-]+$/.test(pathname)) return route.fulfill({ path: 'website' + pathname });
      return route.fulfill({ status: 404, body: '{}' });
    });
    // Observe the real media clock, including a decoder outside the DOM.
    await page.addInitScript(() => {
      const play = HTMLMediaElement.prototype.play;
      HTMLMediaElement.prototype.play = function() {
        if (this.classList.contains('hero-video')) window.decoder = this;
        return play.call(this);
      };
    });

    await page.goto('https://pcl.test/');
    const surface = page.locator('.hero-video');
    await page.waitForFunction(() => window.decoder?.currentTime > 0.1, null, { timeout: 7000 });
    await surface.waitFor({ state: 'visible', timeout: 3000 });
    assert.equal(await surface.evaluate(el => getComputedStyle(el).pointerEvents), 'none');
    assert.ok(await page.evaluate(() => decoder.muted && decoder.loop && !decoder.controls &&
      decoder.hasAttribute('disablepictureinpicture') && decoder.hasAttribute('disableremoteplayback')));
    if (name === 'opera') {
      assert.equal(await page.locator('video').count(), 0);
      const pixels = await surface.evaluate(el => el.toDataURL('image/jpeg', 0.1));
      await page.waitForFunction(prior =>
        document.querySelector('.hero-video').toDataURL('image/jpeg', 0.1) !== prior, pixels, { polling: 200 });
    } else assert.equal(await surface.evaluate(el => el.tagName), 'VIDEO');

    await page.locator('#standings-link').click();
    await page.waitForFunction(() => document.querySelector('#homepage').hidden && decoder.paused);
    await page.locator('#home-link').click();
    await page.waitForFunction(() => !document.querySelector('#homepage').hidden && !decoder.paused);
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await surface.waitFor({ state: 'hidden' });
    assert.ok(await page.evaluate(() => decoder.paused));
    const before = requests;
    await page.reload();
    assert.equal(requests, before);
    assert.equal(await surface.count(), 0);
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await page.waitForFunction(() => window.decoder?.currentTime > 0.1);
    fail = true;
    await page.reload();
    await page.waitForFunction(() => !!(window.decoder || document.querySelector('.hero-video'))?.error);
    await surface.waitFor({ state: 'hidden' });
    assert.ok(await page.locator('.hero-art').isVisible());
    assert.deepEqual(errors, []);
    console.log(name, browser.version(), 'hero playback, navigation, reduced motion and error fallback passed');
  } finally {
    await browser.close();
  }
}

run(process.argv[2] || 'chromium', process.argv[3]).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
