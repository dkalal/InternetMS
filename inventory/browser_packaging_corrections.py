"""Actual browser gates for separate physical returns and measured wastage."""
import os
from pathlib import Path
from unittest.mock import patch
from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import sync_playwright, expect
from .tests_packaging_receipts import ReceiptFixture
from . import tests_packaging_sales as sale_tests
from .models import ContainerAllocation, ContainerStockEvent, InventoryBalance, StockContainer


@override_settings(DEBUG=True, SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False,
    CSRF_COOKIE_SECURE=False, ALLOWED_HOSTS=['localhost', 'testserver'])
class PackagingCorrectionBrowser(ReceiptFixture, StaticLiveServerTestCase):
    invoice = sale_tests.PackagingSaleTests.invoice
    pay = sale_tests.PackagingSaleTests.pay

    @patch('products.packaging.workflows_ready', return_value=True)
    def test_return_then_wastage_keeps_separate_piece_and_mobile_layout(self, ready):
        self.line(); self.receive()
        invoice = self.invoice('50'); self.pay(invoice)
        allocation = ContainerAllocation.objects.get()
        self.client.force_login(self.actor)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel=os.environ.get('PLAYWRIGHT_BROWSER_CHANNEL', 'msedge') or None, headless=True)
            context = browser.new_context(viewport={'width': 1440, 'height': 1000})
            cache = Path(settings.BASE_DIR) / '.backups/cart-checkout/tailwind.js'
            if cache.exists():
                context.route('https://cdn.tailwindcss.com/**', lambda route: route.fulfill(path=str(cache), content_type='application/javascript'))
                context.route('https://cdn.tailwindcss.com', lambda route: route.fulfill(path=str(cache), content_type='application/javascript'))
            context.add_cookies([{'name': settings.SESSION_COOKIE_NAME, 'value': self.client.session.session_key, 'url': self.live_server_url}])
            page = context.new_page(); errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(self.live_server_url + reverse('inventory:invoice_physical_return', args=[invoice.pk]))
            page.locator('[name=allocation]').select_option(str(allocation.pk))
            page.locator('[name=quantity]').fill('20')
            page.locator('[name=reason]').fill('Inspected and measured returned cable')
            page.get_by_role('button', name='Record physical stock change').click()
            page.wait_for_url('**/containers/', timeout=10000)
            expect(page.get_by_role('heading', name='Physical containers')).to_be_visible()
            expect(page.get_by_role('table')).to_be_visible()
            output = Path(settings.BASE_DIR) / '.backups/packaging-corrections'
            output.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(output / 'desktop.png'), full_page=True)
            page.get_by_label('State', exact=True).select_option('returned_piece')
            page.get_by_role('button', name='Apply filters').click()
            expect(page.get_by_role('columnheader', name='Remaining')).to_be_visible()
            expect(page.get_by_role('table').get_by_text('Returned piece', exact=True)).to_be_visible()
            page.get_by_role('link', name='Record wastage').click()
            page.locator('[name=quantity]').fill('5')
            page.locator('[name=reason]').fill('Measured damaged end of returned cable')
            page.get_by_role('button', name='Record physical stock change').click()
            page.wait_for_url('**/containers/', timeout=10000)
            page.set_viewport_size({'width': 320, 'height': 844})
            expect(page.get_by_role('table')).to_be_hidden()
            expect(page.get_by_role('article').filter(has_text='Returned piece')).to_be_visible()
            self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'))
            self.assertEqual(errors, [])
            page.screenshot(path=str(output / 'mobile.png'), full_page=True)
            browser.close()
        returned = ContainerStockEvent.objects.get(kind='return').container
        self.assertEqual(returned.remaining_quantity, 15)
        self.assertEqual(returned.state, 'returned_piece')
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, 3015)


from .tests_packaging_foundation import PackagingFixture


@override_settings(DEBUG=True, SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False,
    CSRF_COOKIE_SECURE=False, ALLOWED_HOSTS=['localhost', 'testserver'])
class PackagingAdministrationBrowser(PackagingFixture, StaticLiveServerTestCase):
    def test_plain_english_configuration_count_price_and_activation_workflow(self):
        self.stock('610')
        self.client.force_login(self.actor)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel=os.environ.get('PLAYWRIGHT_BROWSER_CHANNEL', 'msedge') or None, headless=True)
            context = browser.new_context(viewport={'width': 1440, 'height': 1000})
            cache = Path(settings.BASE_DIR) / '.backups/cart-checkout/tailwind.js'
            if cache.exists():
                context.route('https://cdn.tailwindcss.com/**', lambda route: route.fulfill(path=str(cache), content_type='application/javascript'))
                context.route('https://cdn.tailwindcss.com', lambda route: route.fulfill(path=str(cache), content_type='application/javascript'))
            context.add_cookies([{'name': settings.SESSION_COOKIE_NAME, 'value': self.client.session.session_key, 'url': self.live_server_url}])
            page = context.new_page(); errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            url = self.live_server_url + reverse('product-packaging', args=[self.product.pk])
            page.goto(url)
            expect(page.get_by_role('heading', name='Sell in packs', exact=True)).to_be_visible()
            expect(page.locator('main [lang="en-TZ"]')).to_have_count(1)
            expect(page.get_by_label('Amount in one pack')).to_be_visible()
            configuration_fields = page.locator('[data-package-size-fields]')
            self.assertEqual(len(configuration_fields.evaluate("(node) => getComputedStyle(node).gridTemplateColumns.split(' ')")), 2)
            page.locator('[name=configuration-unit]').select_option(str(self.box.pk))
            page.locator('[name=configuration-factor]').fill('305')
            page.locator('[name=configuration-standard_price]').fill('900')
            page.get_by_role('button', name='Save pack', exact=True).click()
            expect(page.get_by_text('Pack #', exact=False)).to_be_visible()
            page.get_by_text('Edit prices', exact=False).click()
            page.locator('[name^="price_"][name$="-standard_price"]').fill('950')
            page.get_by_role('button', name='Save prices', exact=True).click()
            expect(page.get_by_text('Pack prices saved.')).to_be_visible()
            expect(page.get_by_text('TZS 950', exact=True)).to_be_visible()
            expect(page.get_by_text('Count a total of 610 m.')).to_be_visible()
            page.get_by_role('button', name='Add a pack or piece', exact=True).click()
            expect(page.locator('[name=counted-TOTAL_FORMS]')).to_have_value('2')
            counted_fields = page.locator('[data-counted-rows] [data-counted-fields]')
            expect(counted_fields).to_have_count(2)
            self.assertEqual(len(counted_fields.last.evaluate("(node) => getComputedStyle(node).gridTemplateColumns.split(' ')")), 2)
            page.set_viewport_size({'width': 320, 'height': 844})
            self.assertEqual(len(counted_fields.last.evaluate("(node) => getComputedStyle(node).gridTemplateColumns.split(' ')")), 1)
            self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'))
            page.locator('[name=counted-0-quantity]').fill('300')
            page.locator('[name=counted-1-quantity]').fill('305')
            expect(page.locator('[data-counted-progress]')).to_contain_text('Count 5 m more.')
            page.locator('[name=activation-reason]').fill('I counted two pieces in stock.')
            page.get_by_role('button', name='Turn on pack sales', exact=True).click()
            expect(page.get_by_text('Your count must match the stock on hand shown above.', exact=False)).to_be_visible()
            expect(page.locator('[name=counted-1-quantity]')).to_have_value('305')
            page.locator('[name=counted-0-quantity]').fill('305')
            page.get_by_role('button', name='Turn on pack sales', exact=True).click()
            expect(page.get_by_text('Pack sales are on.')).to_be_visible()
            page.get_by_text('Turn off pack sales', exact=True).click()
            expect(page.get_by_text('Before you turn off pack sales, stock must be zero', exact=False)).to_be_visible()
            page.locator('[name=activation-reason]').fill('Check stock before turning off pack sales.')
            page.get_by_role('button', name='Yes, turn off pack sales', exact=True).click()
            expect(page.get_by_text('To turn off pack sales, stock must be zero', exact=False)).to_be_visible()
            page.goto(url)
            output = Path(settings.BASE_DIR) / '.backups/packaging-administration'
            output.mkdir(parents=True, exist_ok=True)
            page.set_viewport_size({'width': 1440, 'height': 1000})
            page.screenshot(path=str(output / 'desktop.png'), full_page=True)
            page.set_viewport_size({'width': 390, 'height': 844})
            self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'))
            page.screenshot(path=str(output / 'mobile.png'), full_page=True)
            page.get_by_text('Stop using this pack', exact=False).click()
            page.get_by_role('button', name='Confirm removal').click()
            expect(page.get_by_text('This pack is no longer available for new transactions.')).to_be_visible()
            expect(page.get_by_text('Pack sales are on. Add a pack to make it available for sale.')).to_be_visible()
            page.get_by_text('Packs no longer in use (1)', exact=True).click()
            expect(page.get_by_text('305 m per pack', exact=False)).to_be_visible()
            self.assertEqual(errors, [])
            browser.close()
        self.product.refresh_from_db()
        self.assertTrue(self.product.packaging_enabled)
        self.assertFalse(self.product.packaging_definitions.get().is_active)
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, 610)
        self.assertEqual(StockContainer.objects.filter(product=self.product).count(), 2)

@override_settings(DEBUG=True, SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False,
    CSRF_COOKIE_SECURE=False, ALLOWED_HOSTS=['localhost', 'testserver'])
class DirectBillingUnitBrowser(ReceiptFixture, StaticLiveServerTestCase):
    def test_direct_document_loads_product_specific_unit_choices(self):
        self.line(); self.receive()
        expected_label = f'{self.package.unit.label} ({self.package.factor:g} {self.product.sales_unit.label})'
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
            page.goto(self.live_server_url + reverse('billing:document_create', args=[getattr(self, 'document_type', 'invoice')]))
            page.get_by_role('button', name='Items', exact=True).click()
            row = page.locator('.js-line-item').first
            row.locator('select[name$="-product"]').select_option(str(self.product.pk), force=True)
            field = row.locator('[name$="-commercial_unit"]')
            expect(field).to_be_visible()
            expect(field.locator('option')).to_have_count(3)
            field.select_option(label=expected_label)
            row.locator('[name$="-quantity"]').fill('2')
            page.get_by_role('button', name='Document details', exact=True).click()
            page.locator('[name="customer"]').select_option(str(self.customer.pk), force=True)
            page.locator('[name="sale_pricing_category"]').select_option('standard')
            page.locator('[name="tax_rate"]').fill('0')
            doc_type = getattr(self, 'document_type', 'invoice')
            page.get_by_role('button', name=f'Create {doc_type}', exact=True).click()
            page.wait_for_url(f'**/billing/{doc_type}/*/', timeout=10000)
            if doc_type == 'quotation':
                page.get_by_role('button', name='Create invoice', exact=True).click()
                page.wait_for_url('**/billing/invoice/*/', timeout=10000)
            invoice_id = int(page.url.rstrip('/').split('/')[-1])
            page.get_by_role('link', name='Review physical pieces', exact=True).click()
            pieces = page.locator('input[name^="line_"][name*="_container_"]')
            expect(pieces).to_have_count(10)
            pieces.nth(0).fill('305')
            pieces.nth(1).fill('305')
            page.locator('[name="issue_invoice"]').check()
            page.get_by_role('button', name='Save reviewed selections', exact=True).click()
            page.wait_for_url('**/billing/invoice/*/', timeout=10000)

            page.set_viewport_size({'width': 390, 'height': 844})
            self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'))
            self.assertEqual(errors, [])
            browser.close()
        from billing.models import BillingDocument
        document = BillingDocument.objects.get(pk=invoice_id)
        self.assertEqual(document.status, 'issued')
        line = document.items.get()
        self.assertEqual(line.quantity, 2)
        self.assertEqual(line.base_quantity, 610)
        self.assertEqual(line.unit_snapshot, 'Box')
        self.assertEqual(line.unit_price, 900)
        self.assertEqual(line.container_selections.count(), 2)
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, 3050)


class DirectQuotationUnitBrowser(DirectBillingUnitBrowser):
    document_type = 'quotation'
