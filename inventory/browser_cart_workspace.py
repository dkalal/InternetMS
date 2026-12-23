"""Optional Edge checks using synthetic rows in an isolated test database."""
import os
from pathlib import Path
import re

from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import expect, sync_playwright

from . import tests_cart_lifecycle as fixtures
from .models import Cart, InventoryBalance, StockContainer, StockUnit
from .tests_packaging_receipts import ReceiptFixture
from billing.models import BillingDocument


class CartBrowser:
    def browser(self, playwright):
        browser = playwright.chromium.launch(channel=os.environ.get('PLAYWRIGHT_BROWSER_CHANNEL', 'msedge') or None, headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 1000})
        cached = Path(settings.BASE_DIR) / '.backups/cart-checkout/tailwind.js'
        if cached.exists():
            for pattern in ('https://cdn.tailwindcss.com', 'https://cdn.tailwindcss.com/**'):
                context.route(pattern, lambda route: route.fulfill(path=str(cached), content_type='application/javascript'))
        context.add_cookies([{'name': settings.SESSION_COOKIE_NAME,
                             'value': self.client.session.session_key, 'url': self.live_server_url}])
        page = context.new_page()
        return browser, page


@override_settings(DEBUG=True, SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False,
                   CSRF_COOKIE_SECURE=False, ALLOWED_HOSTS=['localhost', 'testserver'])
class CartWorkspaceBrowserChecks(fixtures.CartFixture, CartBrowser, StaticLiveServerTestCase):
    def open_workspace(self, page):
        page.goto(self.live_server_url + reverse('inventory:cart_list'))
        page.get_by_role('button', name='Start sale', exact=True).first.click()
        page.wait_for_url('**/inventory/carts/workspace/**')
        expect(page.get_by_text('A draft is saved when you add an item or save sale details.')).to_be_visible()

    def test_first_add_then_aligned_checkout_buttons_desktop_mobile_and_receipt(self):
        self.product.item_type = 'service'
        self.product.save(update_fields=['item_type'])
        output = Path(settings.BASE_DIR) / '.backups/pos-workspace'
        output.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as playwright:
            browser, page = self.browser(playwright)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            self.open_workspace(page)
            page.screenshot(path=str(output / 'empty-workspace.png'), full_page=True)
            page.get_by_role('button', name='Add Router to sale', exact=True).click()
            page.wait_for_url(re.compile(r'/inventory/carts/\d+/$'))
            page.locator('[name=payment_method]').select_option('cash')
            for width, height, label in ((1440, 1000, 'large-desktop'), (1620, 710, 'desktop'), (1280, 650, 'short-desktop'), (390, 844, 'mobile')):
                size = {'width': width, 'height': height}
                page.set_viewport_size(size)
                if size['width'] < 1200:
                    page.locator('[data-cart-tab=cart]').click()
                quotation = page.get_by_role('button', name='Save as quotation', exact=True)
                payment = page.get_by_role('button', name='Confirm payment & view receipt', exact=True)
                notes = page.get_by_role('button', name='Notes', exact=True)
                notes.scroll_into_view_if_needed()
                notes.click()
                expect(page.get_by_role('dialog', name='Sale notes')).to_be_visible()
                page.get_by_role('button', name='Close dialog').click()
                payment_details = page.get_by_role('region', name='Payment details').bounding_box()
                for action in ('Notes', 'Discount', 'Tax'):
                    button = page.get_by_role('button', name=action, exact=True).bounding_box()
                    self.assertLessEqual(button['y'] + button['height'], payment_details['y'])
                payment.scroll_into_view_if_needed()
                q, p = quotation.bounding_box(), payment.bounding_box()
                self.assertLess(abs(q['y'] - p['y']), 2)
                self.assertLess(abs(q['height'] - p['height']), 2)
                self.assertLess(q['x'], p['x'])
                overflow = page.evaluate('''() => ({
                    pageWidth: document.documentElement.scrollWidth,
                    viewportWidth: window.innerWidth,
                    elements: [...document.querySelectorAll('body *')].filter(
                        node => node.getBoundingClientRect().right > window.innerWidth + 1
                    ).slice(0, 8).map(node => node.tagName + '.' + node.className)
                })''')
                self.assertLessEqual(overflow['pageWidth'], overflow['viewportWidth'], f'{label}: {overflow}')
                page.screenshot(path=str(output / (label + '.png')), full_page=True)
            page.locator('[name=payment_method]').select_option('cash')
            page.get_by_role('button', name='Confirm payment & view receipt', exact=True).click()
            page.locator('[data-confirm-dialog-accept]').click()
            page.wait_for_url('**/billing/receipt/*/print/')
            expect(page.get_by_role('button', name='Print Receipt', exact=True)).to_be_visible()
            self.assertEqual(errors, [])
            browser.close()
        self.assertEqual(Cart.objects.count(), 1)
        self.assertEqual(BillingDocument.objects.filter(document_type='receipt').count(), 1)

    def test_workspace_icons_and_collapsed_navigation_accessible_names(self):
        with sync_playwright() as playwright:
            browser, page = self.browser(playwright)
            page.goto(self.live_server_url + reverse('inventory:cart_list'))

            sidebar = page.get_by_role('complementary', name='Primary navigation')
            inventory = sidebar.get_by_role('link', name='Inventory', exact=True)
            icon = inventory.locator('svg')
            expect(icon).to_have_attribute('aria-hidden', 'true')
            expect(icon).to_have_css('fill', 'none')

            page.get_by_role('button', name='Minimize navigation').click()
            expand = page.get_by_role('button', name='Expand navigation')
            expect(expand).to_have_attribute('aria-expanded', 'false')
            expect(expand.locator('svg')).to_have_css('transform', 'matrix(-1, 0, 0, -1, 0, 0)')
            expect(inventory).to_be_visible()

            expand.click()
            expect(page.get_by_role('button', name='Minimize navigation')).to_have_attribute('aria-expanded', 'true')
            module_icon = page.get_by_role('navigation', name='Inventory sections').get_by_role('link', name='Selling').locator('svg')
            expect(module_icon).to_have_css('fill', 'none')
            browser.close()

    def test_customer_layout_and_quotation_preserve_customer_without_separate_save(self):
        self.product.item_type = "service"
        self.product.save(update_fields=["item_type"])
        with sync_playwright() as playwright:
            browser, page = self.browser(playwright)
            self.open_workspace(page)
            page.get_by_role('button', name='Add Router to sale', exact=True).click()
            page.wait_for_url(re.compile(r'/inventory/carts/\d+/$'))
            page.get_by_role('tab', name='Customer', exact=True).click()
            expect(page.get_by_role('button', name='Save customer', exact=True)).to_have_count(0)
            output = Path(settings.BASE_DIR) / '.backups/pos-workspace'
            output.mkdir(parents=True, exist_ok=True)
            for width in (1440, 800, 390):
                page.set_viewport_size({'width': width, 'height': 1000})
                if width < 1200:
                    page.locator('[data-cart-tab=cart]').click()
                page.get_by_role('tab', name='Customer', exact=True).click()
                table = page.locator('.pos-customer-table')
                fields = table.locator('tbody td')
                boxes = [fields.nth(index).bounding_box() for index in range(3)]
                if width >= 800:
                    expect(table.get_by_role('columnheader')).to_have_count(3)
                    self.assertLess(max(box['y'] for box in boxes) - min(box['y'] for box in boxes), 2)
                    self.assertLess(boxes[0]['x'], boxes[1]['x'])
                    self.assertLess(boxes[1]['x'], boxes[2]['x'])
                else:
                    expect(table.locator('thead')).to_be_hidden()
                    self.assertLess(boxes[0]['y'], boxes[1]['y'])
                    self.assertLess(boxes[1]['y'], boxes[2]['y'])
                self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'))
                page.screenshot(path=str(output / f'compact-customer-{width}.png'), full_page=True)
            page.locator('[name=walk_in_name]').fill('Workspace buyer')
            page.get_by_role('button', name='Save as quotation', exact=True).click()
            page.wait_for_url('**/billing/quotation/*/')
            browser.close()
        self.assertEqual(Cart.objects.get().walk_in_name, 'Workspace buyer')

    def test_open_serial_picker_then_cancel_never_persists_a_draft(self):
        self.product.is_serialized = True
        self.product.save()
        InventoryBalance.objects.create(tenant=self.org, organization=self.org, product=self.product, quantity=1, average_cost=10)
        StockUnit.objects.create(tenant=self.org, organization=self.org, product=self.product, serial_number='BROWSER-WORK-1', unit_cost=10)
        with sync_playwright() as playwright:
            browser, page = self.browser(playwright)
            self.open_workspace(page)
            page.get_by_role('link', name='Select serial', exact=True).click()
            expect(page.get_by_role('heading', name='Add cart item', exact=True)).to_be_visible()
            expect(page.get_by_text('BROWSER-WORK-1', exact=True)).to_be_visible()
            page.get_by_role('link', name='Cancel', exact=True).click()
            expect(page.get_by_text('A draft is saved when you add an item or save sale details.')).to_be_visible()
            browser.close()
        self.assertFalse(Cart.objects.exists())


@override_settings(CART_COMMERCIAL_PACKAGING_ENABLED=True, DEBUG=True, SECURE_SSL_REDIRECT=False,
                   SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False, ALLOWED_HOSTS=['localhost', 'testserver'])
class PackagingCartBrowserChecks(ReceiptFixture, CartBrowser, StaticLiveServerTestCase):
    @override_settings(CART_COMMERCIAL_PACKAGING_ENABLED=False)
    def test_disabled_picker_stays_hidden_on_desktop_and_mobile(self):
        self.line()
        self.receive()
        self.client.force_login(self.actor)
        workspace = self.client.post(reverse('inventory:cart_create')).url
        with sync_playwright() as playwright:
            browser, page = self.browser(playwright)
            page.goto(self.live_server_url + workspace)
            expect(page.locator(f'[data-pos-product-card="{self.product.pk}"]')).to_have_count(0)
            expect(page.get_by_text('Select unit and pieces', exact=True)).to_have_count(0)
            page.set_viewport_size({'width': 390, 'height': 844})
            page.goto(self.live_server_url + workspace + f'?line=1&product={self.product.pk}')
            expect(page.get_by_role('heading', name='Product and quantity')).to_be_visible()
            expect(page.locator('[data-piece-review], [name=sale_packaging]')).to_have_count(0)
            self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'))
            browser.close()

    def test_suggest_and_save_adjusted_meter_quantity(self):
        self.line()
        self.receive()
        self.client.force_login(self.actor)
        cart = Cart.objects.create(tenant=self.org, organization=self.org, created_by=self.actor)
        piece = StockContainer.objects.order_by('pk').first()
        add = reverse('inventory:cart_line_create', args=[cart.pk])
        response = self.client.post(add, {
            'product': self.product.pk, 'quantity': '25', 'discount_amount': '0',
            'sale_configuration': self.product.packaging_version, f'container_{piece.pk}': '25',
        })
        self.assertEqual(response.status_code, 302)

        with sync_playwright() as playwright:
            browser, page = self.browser(playwright)
            page.goto(self.live_server_url + reverse('inventory:cart_detail', args=[cart.pk]))
            page.locator('[data-pos-lines]').get_by_role('link', name=self.product.name, exact=True).click()
            expect(page.locator('[data-piece-progress]')).to_have_text('25 of 25 base units allocated.')
            page.set_viewport_size({'width': 390, 'height': 844})
            page.get_by_label('Selling unit').select_option(str(self.package.pk))
            expect(page.locator('[data-selected-piece-unit]')).to_contain_text('Choose one unopened')
            page.get_by_label('New total quantity').fill('0.2')
            expect(page.locator('[data-piece-progress]')).to_have_text(
                'Enter a whole quantity to see how many base units to allocate.'
            )
            page.get_by_label('Selling unit').select_option('')
            page.get_by_label('New total quantity').fill('40')
            expect(page.locator('[data-piece-progress]')).to_have_text('25 of 40 base units allocated. Allocate 15 more.')
            self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'))
            page.get_by_role('button', name='Suggest pieces').click()
            expect(page.get_by_text('Review the suggested pieces, then save when ready.')).to_be_visible()
            expect(page.locator('[data-piece-progress]')).to_have_text('40 of 40 base units allocated.')
            expect(page.get_by_text('25 m', exact=True)).to_be_visible()
            page.get_by_role('button', name='Update cart item').click()
            page.wait_for_url(self.live_server_url + reverse('inventory:cart_detail', args=[cart.pk]))
            browser.close()

        self.assertEqual(cart.lines.get().quantity, 40)
        self.assertEqual(cart.lines.get().container_selections.get().base_quantity, 40)
