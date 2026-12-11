"""Real browser regression for explicit commercial-unit and physical-piece entry."""
import os
from pathlib import Path
from unittest.mock import patch
from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import sync_playwright, expect
from products.models import Product, UnitOfMeasure
from .tests_packaging_receipts import ReceiptFixture
from .models import Cart, InventoryBalance, StockContainer


@override_settings(CART_COMMERCIAL_PACKAGING_ENABLED=True, DEBUG=True, SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False,
    CSRF_COOKIE_SECURE=False, ALLOWED_HOSTS=['localhost', 'testserver'])
class PackagingSaleBrowser(ReceiptFixture, StaticLiveServerTestCase):
    @patch('products.packaging.workflows_ready', return_value=True)
    def test_commercial_unit_piece_review_and_mobile_layout(self, ready):
        self.line(); self.receive()
        Product.objects.unscoped().filter(pk=self.product.pk).update(
            allow_wholesale=True, wholesale_min_quantity=305, wholesale_price=2,
        )
        pc = UnitOfMeasure.objects.create(tenant=self.org, organization=self.org, name='Piece', symbol='pc')
        small = self.configure(unit_id=pc.pk, factor='100', prices={'standard_price': '350'})
        cart = Cart.objects.create(tenant=self.org, organization=self.org, created_by=self.actor,
                                   sale_pricing_category=Cart.SalePricingCategory.LEGACY_RETAIL)
        container = StockContainer.objects.order_by('pk').first()
        self.client.force_login(self.actor)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel=os.environ.get('PLAYWRIGHT_BROWSER_CHANNEL', 'msedge') or None, headless=True)
            context = browser.new_context(viewport={'width': 1440, 'height': 1000})
            cache = Path(settings.BASE_DIR) / '.backups/cart-checkout/tailwind.js'
            if cache.exists():
                context.route('https://cdn.tailwindcss.com/**', lambda route: route.fulfill(path=str(cache), content_type='application/javascript'))
                context.route('https://cdn.tailwindcss.com', lambda route: route.fulfill(path=str(cache), content_type='application/javascript'))
            context.add_cookies([{'name': settings.SESSION_COOKIE_NAME, 'value': self.client.session.session_key, 'url': self.live_server_url}])
            page = context.new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(self.live_server_url + reverse('inventory:cart_line_create', args=[cart.pk]) + f'?product={self.product.pk}')
            expect(page.get_by_text('Selections reserve no stock.', exact=False)).to_be_visible()
            unit = page.locator('[name=sale_packaging]')
            unit.select_option(str(small.pk))
            expect(page.get_by_text('No unopened pc (100 m) is in stock.', exact=False)).to_be_visible()
            expect(page.locator('[data-piece-quantity]')).to_have_count(0)
            expect(page.get_by_role('button', name='Add to cart', exact=True)).to_be_disabled()
            unit.select_option('')
            expect(page.get_by_text('Enter how much to take from each piece in m.')).to_be_visible()
            expect(page.locator(f'[name=container_{container.pk}]')).to_be_visible()
            unit.select_option(str(self.package.pk))
            expect(page.get_by_text('Choose one unopened Box (305 m)', exact=False)).to_be_visible()
            page.locator('[name=quantity]').fill('1')
            page.locator(f'[name=container_{container.pk}]').fill('305')
            page.get_by_role('button', name='Add to cart', exact=True).click()
            page.wait_for_url('**/carts/' + str(cart.pk) + '/', timeout=10000)
            edit_link = page.get_by_role('link', name=self.product.name, exact=True)
            expect(edit_link).to_be_visible()
            edit_path = edit_link.get_attribute('href')
            row = page.locator('[data-pos-line]')
            card = page.locator(f'[data-pos-product-card="{self.product.pk}"]')
            expect(row.locator('[data-pos-price-mode]')).to_have_text('Standard price')
            expect(row.locator('[data-pos-unit-price]')).to_have_text('900')
            expect(card.locator('[data-pos-card-price]')).to_have_text('3')
            expect(card.locator('[data-pos-card-quantity]')).to_have_text('In cart: 305 m')
            page.get_by_role('button', name=f'Increase {self.product.name} quantity').click()
            expect(row.locator('[data-pos-quantity]')).to_have_value('2')
            expect(card.locator('[data-pos-card-price]')).to_have_text('3')
            expect(card.locator('[data-pos-card-quantity]')).to_have_text('In cart: 610 m')
            page.get_by_role('button', name=f'Decrease {self.product.name} quantity').click()
            expect(row.locator('[data-pos-quantity]')).to_have_value('1')
            page.set_viewport_size({'width': 390, 'height': 844})
            self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'))
            self.assertEqual(errors, [])
            browser.close()
        line = cart.lines.get()
        self.assertEqual(edit_path, reverse('inventory:cart_line_edit', args=[cart.pk, line.pk]))
        self.assertEqual(line.base_quantity, 305)
        self.assertEqual(line.unit_price, 900)
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, 3050)
