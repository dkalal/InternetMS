from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings

from billing.models import BillingDocument, CustomerSubscription
from customers.models import Customer
from internetservices.showcase import LocalShowcaseMiddleware
from inventory.models import Purchase, StockMovement
from users.models import Organization, TenantMembership
from work_reports.models import TechnicianWorkReport


class LocalShowcaseMiddlewareTests(SimpleTestCase):
    def test_only_direct_loopback_is_allowed(self):
        middleware = LocalShowcaseMiddleware(lambda request: HttpResponse('OK'))
        for address, expected in [('127.0.0.1', 200), ('::1', 200), ('192.0.2.50', 403)]:
            with self.subTest(address=address):
                request = RequestFactory().get('/', REMOTE_ADDR=address, HTTP_X_FORWARDED_FOR='127.0.0.1')
                self.assertEqual(middleware(request).status_code, expected)


class ShowcaseSeedTests(TestCase):
    def test_normal_settings_refuse_before_queries(self):
        with override_settings(SETTINGS_MODULE='internetservices.settings'):
            with self.assertNumQueries(0):
                with self.assertRaisesMessage(CommandError, 'Use --settings='):
                    call_command('seed_showcase', stdout=StringIO())

    @override_settings(SETTINGS_MODULE='internetservices.showcase_settings')
    def test_seed_uses_roles_and_domain_history_and_refuses_to_duplicate(self):
        output = StringIO()
        call_command('seed_showcase', stdout=output)
        tenant = Organization.objects.get(slug='kifaru-connect-demo')
        memberships = TenantMembership.objects.filter(tenant=tenant)
        self.assertCountEqual(memberships.values_list('base_role', flat=True), [
            TenantMembership.BaseRole.ADMIN_MANAGER, TenantMembership.BaseRole.SALES,
            TenantMembership.BaseRole.TECHNICIAN,
        ])
        for line in output.getvalue().splitlines()[-3:]:
            username, password = line.split()
            user = get_user_model().objects.get(username=username)
            self.assertTrue(user.check_password(password))
            self.assertFalse(user.is_staff or user.is_superuser)
        self.assertEqual(CustomerSubscription.objects.filter(tenant=tenant).count(), 3)
        self.assertEqual(BillingDocument.objects.filter(tenant=tenant, document_type='invoice').count(), 3)
        self.assertEqual(BillingDocument.objects.filter(tenant=tenant, document_type='receipt').count(), 1)
        self.assertEqual(Purchase.objects.filter(tenant=tenant, status='confirmed').count(), 1)
        self.assertEqual(StockMovement.objects.filter(tenant=tenant).count(), 5)
        self.assertCountEqual(
            TechnicianWorkReport.objects.filter(tenant=tenant).values_list('status', flat=True),
            [TechnicianWorkReport.Status.APPROVED, TechnicianWorkReport.Status.SUBMITTED],
        )
        with self.assertRaisesMessage(CommandError, 'already contains workspace data'):
            call_command('seed_showcase', stdout=StringIO())
        self.assertEqual(Customer.objects.filter(tenant=tenant).count(), 3)

    @override_settings(SETTINGS_MODULE='internetservices.showcase_settings')
    def test_failed_seed_rolls_back_and_emits_no_credentials(self):
        output = StringIO()
        with patch('users.management.commands.seed_showcase.seed_inventory', side_effect=RuntimeError('fixture failure')):
            with self.assertRaisesMessage(RuntimeError, 'fixture failure'):
                call_command('seed_showcase', stdout=output)
        self.assertFalse(Organization.objects.filter(slug='kifaru-connect-demo').exists())
        self.assertFalse(get_user_model().objects.exists())
        self.assertEqual(output.getvalue(), '')
