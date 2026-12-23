"""Optional Edge regression checks with only the Django live server reachable."""
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import expect, sync_playwright

from . import browser_serial_validation as serial
from .models import Purchase


@override_settings(DEBUG=True, SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False,
                   CSRF_COOKIE_SECURE=False, ALLOWED_HOSTS=['localhost', 'testserver'])
class OfflineControls(StaticLiveServerTestCase):
    make_product = serial.SerialFeedbackBrowserChecks.make_product
    setUp = serial.SerialFeedbackBrowserChecks.setUp
    sizes = [(1920, 1080), (1366, 768), (1280, 720), (1024, 768),
             (768, 1024), (390, 844), (360, 800)]

    def open_page(self, name):
        playwright = self.enterContext(sync_playwright())
        browser, page = serial.SerialFeedbackBrowserChecks.browser(self, playwright)
        self.addCleanup(browser.close)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('**/*', lambda route: route.continue_()
                   if route.request.url.startswith(self.live_server_url + '/') else route.abort())
        page.goto(self.live_server_url + reverse('inventory:' + name))
        self.addCleanup(self.assertEqual, errors, [])
        return page

    def check_hit(self, element):
        element.scroll_into_view_if_needed()
        self.assertTrue(element.evaluate("""el => {
            const r = el.getBoundingClientRect();
            return el.contains(document.elementFromPoint(r.x + r.width/2, r.y + r.height/2));
        }"""))

    def test_stock_product_and_direction(self):
        page = self.open_page('stock_adjust')
        search = page.locator('#id_product-search')
        menu = page.locator('#id_product-options')
        expect(menu).to_be_hidden()
        for width, height in self.sizes:
            with self.subTest(width=width):
                page.set_viewport_size(dict(width=width, height=height))
                self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), width)
                search.click()
                expect(menu).to_be_visible()
                search.press('Escape')
                expect(menu).to_be_hidden()
                search.fill(self.product.name)
                expect(menu.get_by_role('option').filter(has_text=self.product.name)).to_be_visible()
                search.press('ArrowDown')
                search.press('Enter')
                expect(page.locator('[name=product]')).to_have_value(str(self.product.pk))
                search.click()
                page.locator('.jims-page-title').click()
                expect(menu).to_be_hidden()
                for direction in ('increase', 'decrease'):
                    radio = page.locator('[name=direction][value=' + direction + ']')
                    self.check_hit(radio)
                    radio.click()
                    expect(radio).to_be_checked()

    def test_toolbar_and_import_cycles(self):
        self.addCleanup(lambda: self.assertFalse(Purchase.objects.exists()))
        page = self.open_page('purchase_create')
        summary = page.locator('.purchase-more summary')
        opener = page.locator('[data-open-paste-rows]')
        dialog = page.locator('[data-paste-rows-dialog]')
        source = page.locator('[data-paste-rows-input]')
        pasted = self.product.sku + '\t2\t100'
        overflow = page.locator('body').evaluate('el => getComputedStyle(el).overflow')
        for width, height in self.sizes:
            with self.subTest(width=width):
                page.set_viewport_size(dict(width=width, height=height))
                self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), width)
                expect(dialog).to_be_hidden()
                self.check_hit(summary)
                summary.press('Enter')
                expect(opener).to_be_visible()
                opener.click()
                expect(dialog).to_be_visible()
                if width == self.sizes[0][0]:
                    page.locator('#import-paste-tab').click()
                    source.fill(pasted)
                expect(source).to_have_value(pasted)
                expect(dialog.locator('.import-download')).to_have_attribute(
                    'href', reverse('inventory:purchase_rows_template'))
                page.keyboard.press('Tab')
                self.assertTrue(dialog.evaluate('el => el.contains(document.activeElement)'))
                page.keyboard.press('Escape')
                expect(dialog).to_be_hidden()
                expect(opener).to_be_focused()
                expect(page.locator('body')).to_have_css('overflow', overflow)
                summary.click()
                expect(opener).to_be_hidden()
        summary.click()
        create = page.locator('[data-open-quick-product]')
        create.click()
        expect(page.frame_locator('[data-create-record-frame]').locator('.product-entry')).to_be_visible()
        page.locator('[data-close-create-record]').click()
        expect(create).to_be_focused()
        expect(page.locator('body')).to_have_css('overflow', overflow)
        self.check_hit(summary)

    def test_multiple_products_and_tracking_survive_cancel(self):
        other = self.make_product(organization=self.organization, category=self.category,
                                  unit=self.unit, name='Office Switch', sku='SW-02')
        self.addCleanup(lambda: self.assertFalse(Purchase.objects.exists()))
        page = self.open_page('purchase_create')
        page.locator('[data-open-bulk-products]').click()
        results = page.locator('[data-bulk-product-results]')
        for product in (self.product, other):
            results.locator('label').filter(has_text=product.name).get_by_role('checkbox').check()
        page.locator('[data-add-bulk-products]').click()
        expect(page.locator('[data-bulk-product-dialog]')).to_be_hidden()
        lines = page.locator('[data-purchase-line]')
        row = lines.filter(has=page.locator('option', has_text=self.product.name))
        quantity = row.locator('[name$="-quantity"]')
        cost = row.locator('[name$="-unit_cost"]')
        quantity.fill('2')
        cost.fill('75')
        row.locator('[data-open-line-details]').click()
        serials = page.locator('[data-tracking-panel] [name$="-serial_numbers"]')
        serials.fill('NEW-A\nNEW-B')
        page.locator('[data-close-line-details]').click()
        page.locator('.purchase-more summary').click()
        page.locator('[data-open-paste-rows]').click()
        page.locator('[data-import-close]').click()
        expect(quantity).to_have_value('2')
        expect(cost).to_have_value('75')
        expect(lines.filter(has=page.locator('option', has_text=other.name))).to_have_count(1)
        row.locator('[data-open-line-details]').click()
        expect(serials).to_have_value('NEW-A\nNEW-B')
