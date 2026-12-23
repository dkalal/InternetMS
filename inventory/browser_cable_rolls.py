"""Synthetic Edge verification for continuous cable; explicit browser test target."""
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import sync_playwright, expect
from .tests_box_opening import BoxOpeningFixture
from .browser_cart_workspace import CartBrowser
from .models import CableRoll


@override_settings(DEBUG=True, SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False,
                   CSRF_COOKIE_SECURE=False, ALLOWED_HOSTS=['localhost', 'testserver'])
class CableRollBrowserChecks(BoxOpeningFixture, CartBrowser, StaticLiveServerTestCase):
    def test_confirm_new_roll_keeps_old_piece_and_pos_shows_longest(self):
        self.open()
        self.pay(self.meter, 300)
        self.client.force_login(self.sales)
        with sync_playwright() as playwright:
            browser, page = self.browser(playwright)
            try:
                page.goto(self.live_server_url + reverse('inventory:box_opening_confirm', args=[self.rule.pk]) + '?requested_meters=10')
                expect(page.get_by_label('Required continuous length (whole meters)')).to_have_value('10')
                page.get_by_role('button', name='Confirm opening', exact=True).click()
                page.wait_for_url('**/products/**')
            finally:
                browser.close()
        self.assertEqual(list(CableRoll.objects.order_by('pk').values_list('remaining_meters', flat=True)), [5, 305])
        self.pay(self.meter, 10)
        workspace = self.client.post(reverse('inventory:cart_create')).url
        with sync_playwright() as playwright:
            browser, page = self.browser(playwright)
            try:
                page.goto(self.live_server_url + workspace + '?q=' + self.meter.sku)
                card = page.locator(f'[data-pos-product-card="{self.meter.pk}"]')
                expect(card.get_by_text('300 Meter in stock')).to_be_visible()
                expect(card.locator('.pos-product-roll dd').last).to_have_text('295 m')
                for width in (1620, 1280, 390, 320):
                    with self.subTest(width=width):
                        page.set_viewport_size({'width': width, 'height': 710})
                        add = card.get_by_role('button', name='Add CABLE-M to sale').bounding_box()
                        open_box = card.get_by_role('link', name='Open box').bounding_box()
                        self.assertAlmostEqual(add['y'], open_box['y'], delta=1)
                        self.assertLessEqual(add['x'] + add['width'], open_box['x'])
                        self.assertGreaterEqual(min(add['height'], open_box['height']), 44)
            finally:
                browser.close()
        self.pay(self.meter, 4)
        self.assertEqual(list(CableRoll.objects.order_by('pk').values_list('remaining_meters', flat=True)), [1, 295])

    def test_compact_catalogue_keeps_stock_and_actions_at_mobile_and_desktop_widths(self):
        self.open()
        unavailable = self.product('ROUTER', 'Piece', 100, 200)
        self.product('LONG-PRODUCT-NAME-' * 3, 'Piece', 100, 200)
        self.client.force_login(self.sales)
        workspace = self.client.post(reverse('inventory:cart_create')).url

        with sync_playwright() as playwright:
            browser, page = self.browser(playwright)
            try:
                page.goto(self.live_server_url + workspace)
                grid = page.locator('.jims-pos-catalog-grid')
                box = grid.locator(f'[data-pos-product-card="{self.box.pk}"]')
                meter = grid.locator(f'[data-pos-product-card="{self.meter.pk}"]')
                sold_out = grid.locator(f'[data-pos-product-card="{unavailable.pk}"]')
                expect(box.get_by_text('9 Box in stock')).to_be_visible()
                expect(meter.get_by_text('305 Meter in stock')).to_be_visible()
                expect(meter.get_by_role('link', name='Open box')).to_have_count(0)
                expect(sold_out.get_by_text('Out of stock')).to_be_visible()
                expect(sold_out.get_by_role('button', name='Unavailable')).to_be_disabled()
                expect(box.locator('[data-pos-image-placeholder]')).to_be_visible()

                for width, minimum_columns in ((1440, 4), (1024, 3), (390, 2), (320, 1)):
                    with self.subTest(width=width):
                        page.set_viewport_size({'width': width, 'height': 900})
                        columns = grid.evaluate("node => getComputedStyle(node).gridTemplateColumns.split(' ').length")
                        self.assertGreaterEqual(columns, minimum_columns)
                        self.assertTrue(grid.evaluate("""node => [...node.children].every(
                            card => card.scrollWidth <= card.clientWidth + 1
                        )"""))
                        self.assertGreaterEqual(box.get_by_role('button', name='Add CABLE-BOX to sale').bounding_box()['height'], 44)

                page.set_viewport_size({'width': 1440, 'height': 900})
                box.get_by_role('button', name='Add CABLE-BOX to sale').click()
                expect(box.locator('[data-pos-card-count]')).to_have_text('1')
            finally:
                browser.close()
