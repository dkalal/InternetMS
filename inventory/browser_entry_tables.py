"""Optional browser verification for the catalog-style entry tables."""
from pathlib import Path
from datetime import date
import os

from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import expect, sync_playwright

from billing.models import BillingDocument
from customers.models import Customer
from inventory import tests_purchase_workspace as fixtures
from services.models import Package


@override_settings(DEBUG=True, SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False,
                   CSRF_COOKIE_SECURE=False, ALLOWED_HOSTS=['localhost', 'testserver'],
                   STORAGES={
                       'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
                       'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
                   })
class EntryTableBrowserChecks(StaticLiveServerTestCase):
    setUp = fixtures.UnifiedPurchaseWorkspaceTests.setUp
    make_product = fixtures.UnifiedPurchaseWorkspaceTests.make_product

    def open_browser(self, playwright):
        browser = playwright.chromium.launch(channel='msedge', headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 900})
        context.add_cookies([{'name': settings.SESSION_COOKIE_NAME,
                              'value': self.client.session.session_key, 'url': self.live_server_url}])
        tailwind = Path(os.environ.get('ENTRY_TABLE_TAILWIND_PATH') or
                        settings.BASE_DIR / '.backups/cart-checkout/tailwind.js')
        if tailwind.is_file():
            context.route('https://cdn.tailwindcss.com/**', lambda route: route.fulfill(
                path=str(tailwind), content_type='application/javascript'))
        return browser, context.new_page()

    def test_billing_lists_scroll_to_pagination_at_desktop_and_mobile_widths(self):
        customer = Customer.objects.create(organization=self.organization, tenant=self.organization,
                                           name='Scroll Test Customer', customer_type='internet', location='Moshi')
        doc_types = ('invoice', 'receipt', 'quotation')
        day = date(2026, 1, 1)
        for doc_type in doc_types:
            for index in range(30):
                BillingDocument.objects.create(organization=self.organization, tenant=self.organization,
                    document_type=doc_type, number=f'{doc_type}-{index:02}', customer=customer,
                    issue_date=day, due_date=day, status='paid' if doc_type == 'receipt' else 'draft',
                    payment_date=day if doc_type == 'receipt' else None,
                    payment_method='cash' if doc_type == 'receipt' else '')
        with sync_playwright() as playwright:
            browser, page = self.open_browser(playwright)
            for width in (1440, 320):
                page.set_viewport_size({'width': width, 'height': 820})
                for doc_type in doc_types:
                    with self.subTest(width=width, doc_type=doc_type):
                        response = page.goto(self.live_server_url + reverse('billing:document_list', args=[doc_type]))
                        self.assertEqual(response.status, 200)
                        table_region = page.locator('.jims-document-table-scroll')
                        expect(table_region.locator('tbody tr')).to_have_count(25)
                        self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'))
                        if width == 320:
                            table_region.focus()
                            page.keyboard.press('ArrowRight')
                            page.wait_for_function("document.querySelector('.jims-document-table-scroll').scrollLeft > 0")
                        page.mouse.move(width - 25, 650)
                        page.mouse.wheel(0, 5000)
                        expect(page.get_by_role('link', name='Next page')).to_be_in_viewport()
                        self.assertGreater(page.evaluate('window.scrollY'), 0)
            browser.close()

    def test_purchase_layout_uses_available_width_and_preserves_tracking_draft(self):
        with sync_playwright() as playwright:
            browser, page = self.open_browser(playwright)
            page.goto(self.live_server_url + reverse('inventory:purchase_create'))
            header = page.locator('.purchase-grid-heading')
            row = page.locator('[data-purchase-line]').first
            page.set_viewport_size({'width': 1600, 'height': 900})
            expect(header).to_be_visible()
            row.get_by_role('button', name='Tracking details for line 1: Add details').click()
            tracking = page.locator('[data-tracking-panel]')
            expect(page.locator('[data-purchase-grid-layout] > [data-tracking-panel]')).to_be_visible()
            batch = tracking.get_by_label('Batch reference')
            batch.fill('DRAFT-42')
            for width in (1200, 1024, 768, 390, 320):
                with self.subTest(width=width):
                    page.set_viewport_size({'width': width, 'height': 844})
                    expect(row.locator('[data-inline-tracking-host] > [data-tracking-panel]')).to_be_visible()
                    expect(batch).to_have_value('DRAFT-42')
                    self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'))
            expect(header).to_be_hidden()
            page.locator('.purchase-more summary').click()
            expect(page.get_by_role('button', name='Import / paste rows')).to_be_in_viewport()
            self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'))
            page.locator('.purchase-more summary').click()
            page.set_viewport_size({'width': 1024, 'height': 844})
            expect(header).to_be_hidden()
            page.get_by_role('button', name='Minimize navigation').click()
            expect(header).to_be_visible()
            expect(batch).to_have_value('DRAFT-42')
            page.set_viewport_size({'width': 320, 'height': 844})
            page.get_by_role('button', name='Close tracking details').click()
            expect(row.get_by_role('button', name='Tracking details for line 1: Batch set')).to_be_focused()
            page.get_by_role('button', name='Add row').click()
            expect(page.locator('[data-purchase-line]')).to_have_count(2)
            expect(page.get_by_role('button', name='Save & Review')).to_be_visible()
            browser.close()

    def test_requested_forms_reflow_and_customer_package_rows_update(self):
        tenant = {'organization': self.organization, 'tenant': self.organization}
        customer = Customer.objects.create(**tenant, name='Internet customer',
                                           customer_type='internet', location='Moshi')
        invoice = BillingDocument.objects.create(
            **tenant, customer=customer, document_type='invoice', status='draft',
            number='INV-ENTRY-1', issue_date=date.today(), created_by=self.admin,
        )
        Package.objects.create(**tenant, name='Home Fiber', package_type='indoor',
                               speed='20 Mbps', monthly_fee=65000, setup_fee=0)
        routes = (
            (reverse('package-create'), '.jims-entry-fields'),
            (reverse('inventory:stock_adjust'), '.jims-entry-fields'),
            (reverse('billing:document_edit', args=['invoice', invoice.pk]), '.jims-billing-entry-table'),
            (reverse('billing:document_create', args=['quotation']), '.jims-billing-entry-table'),
            (reverse('customer-update', args=[customer.pk]), '.jims-entry-fields'),
            (reverse('customer-create'), '.jims-entry-fields'),
        )
        with sync_playwright() as playwright:
            browser, page = self.open_browser(playwright)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            for url, selector in routes:
                with self.subTest(url=url):
                    page.set_viewport_size({'width': 1440, 'height': 900})
                    response = page.goto(self.live_server_url + url)
                    self.assertEqual(response.status, 200)
                    if selector == '.jims-billing-entry-table':
                        page.get_by_role('button', name='Items', exact=True).click()
                        expect(page.locator('.jims-line-item-header')).to_be_visible()
                    expect(page.locator(selector).first).to_be_visible()
                    for width in (1440, 1024, 768, 390, 320):
                        with self.subTest(width=width):
                            page.set_viewport_size({'width': width, 'height': 900})
                            self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'))

            page.locator('#customer-type-select').select_option('internet')
            page.locator('[data-package-open]').click()
            page.locator('[data-package-option]').filter(has_text='Home Fiber').locator('input').check()
            page.get_by_role('button', name='Use selection').click()
            selected = page.get_by_role('table', name='Selected service packages')
            expect(selected.get_by_role('rowheader', name='Home Fiber')).to_be_visible()
            expect(selected.get_by_role('cell', name='TZS 65,000')).to_be_visible()
            page.locator('[data-package-open]').click()
            page.locator('[data-package-option]').filter(has_text='Home Fiber').locator('input').uncheck()
            page.get_by_role('button', name='Use selection').click()
            expect(selected).to_be_hidden()
            expect(page.locator('[data-package-summary-empty]')).to_be_visible()
            self.assertEqual(errors, [])
            browser.close()

    def test_entry_tables_desktop_mobile_and_supplier_errors(self):
        output = Path(settings.BASE_DIR) / 'docs/screenshots/entry-tables'
        output.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='msedge', headless=True)
            context = browser.new_context(viewport={'width': 1440, 'height': 960})
            context.add_cookies([{
                'name': settings.SESSION_COOKIE_NAME,
                'value': self.client.session.session_key,
                'domain': 'localhost', 'path': '/',
            }])
            page = context.new_page()
            cached_tailwind = os.environ.get('ENTRY_TABLE_TAILWIND_PATH')
            if cached_tailwind:
                context.route('https://cdn.tailwindcss.com/', lambda route: route.fulfill(
                    path=cached_tailwind, content_type='application/javascript'))
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            for name, url, header in (
                ('purchase', '/inventory/purchases/new/', '.purchase-grid-heading'),
                ('quotation', '/billing/quotation/create/', '.jims-line-item-header'),
                ('invoice', '/billing/invoice/create/', '.jims-line-item-header'),
                ('supplier', '/inventory/suppliers/new/', '.jims-entry-table thead th'),
            ):
                page.set_viewport_size({'width': 1440, 'height': 960})
                response = page.goto(self.live_server_url + url)
                self.assertEqual(response.status, 200)
                page.wait_for_function("getComputedStyle(document.body).fontFamily.includes('sans')")
                if name in ('quotation', 'invoice'):
                    page.locator('[data-document-tab="items"]').click()
                    expect(page.locator('#document-items-panel')).to_be_visible()
                    headings = page.locator('.jims-line-item-header > div')
                    cells = page.locator('.js-line-item').first.locator('.jims-line-item-grid > *')
                    for index in range(8):
                        self.assertAlmostEqual(headings.nth(index).bounding_box()['x'],
                                               cells.nth(index).bounding_box()['x'], delta=1)
                expect(page.locator(header).first).to_have_css('background-color', 'rgb(245, 243, 255)')
                page.screenshot(path=str(output / f'{name}-desktop.png'), full_page=True)
                page.set_viewport_size({'width': 1024, 'height': 960})
                self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), name + ' tablet')
                page.set_viewport_size({'width': 390, 'height': 844})
                self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), name)
                page.screenshot(path=str(output / f'{name}-mobile.png'), full_page=True)
            page.locator('details.jims-entry-details > summary').click()
            expect(page.locator('#id_notes')).to_be_visible()
            page.locator('#id_company_name').fill('')
            # Bypass native validation to exercise server-rendered field errors.
            page.locator('form[data-unsaved-form]').evaluate('(form) => { form.noValidate = true; }')
            page.get_by_role('button', name='Save supplier').click()
            expect(page.locator('#id_company_name')).to_be_visible()
            expect(page.get_by_text('This field is required.', exact=True)).to_be_visible()
            self.assertEqual(errors, [])
            browser.close()
