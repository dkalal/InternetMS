"""Opt-in Edge regression for local CSS on synthetic tenant pages."""
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import expect, sync_playwright

from customers.models import Customer
from . import browser_serial_validation as serial


@override_settings(DEBUG=True, SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False,
                   CSRF_COOKIE_SECURE=False, ALLOWED_HOSTS=['localhost', 'testserver'])
class LocalStyles(StaticLiveServerTestCase):
    setUp = serial.SerialFeedbackBrowserChecks.setUp
    make_product = serial.SerialFeedbackBrowserChecks.make_product

    def test_offline_navigation_and_breakpoints(self):
        customer = Customer.objects.create(organization=self.organization, tenant=self.organization,
                                           name='Synthetic Customer', customer_type='internet', location='Moshi')
        paths = [reverse('main_app:workspace_home'), reverse('inventory:dashboard'),
                 reverse('customer-list'), reverse('customer-create'),
                 reverse('customer-detail', args=[customer.pk]), reverse('product-list'),
                 reverse('product-create'), reverse('product-update', args=[self.product.pk]),
                 reverse('inventory:purchase_create')]
        with sync_playwright() as playwright:
            browser, page = serial.SerialFeedbackBrowserChecks.browser(self, playwright)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))

            def local_only(route):
                if route.request.url.startswith(self.live_server_url + '/'):
                    route.continue_()
                else:
                    errors.append(route.request.resource_type)
                    route.abort()

            page.route('**/*', local_only)
            for path in paths:
                with self.subTest(path=path):
                    self.assertEqual(page.goto(self.live_server_url + path).status, 200)
                    expect(page.locator('link[href$="/jims-tailwind.css"]')).to_have_count(1)
                    expect(page.locator('body')).to_have_css('box-sizing', 'border-box')
                    expect(page.locator('body')).to_have_css('margin', '0px')
                    for width in (360, 390, 639, 640, 641, 767, 768, 769, 1023, 1024, 1025,
                                  1279, 1280, 1281, 1366, 1535, 1536, 1537, 1920):
                        page.set_viewport_size({'width': width, 'height': 900})
                        toggle = page.locator('[data-nav-toggle]')
                        panel = page.locator('[data-nav-panel]')
                        self.assertEqual(toggle.is_visible(), width < 1024, width)
                        self.assertEqual(panel.is_visible(), width >= 1024, width)
                        self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), width)
            self.assertEqual(errors, [])
            browser.close()
