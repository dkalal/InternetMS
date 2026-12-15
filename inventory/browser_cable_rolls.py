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
                expect(page.get_by_text('Open rolls: 300 m total. Longest continuous piece: 295 m.')).to_be_visible()
            finally:
                browser.close()
        self.pay(self.meter, 4)
        self.assertEqual(list(CableRoll.objects.order_by('pk').values_list('remaining_meters', flat=True)), [1, 295])
