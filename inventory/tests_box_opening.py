from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import close_old_connections
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse

from billing.services import BillingService, BillingServiceError, LineItemInput
from customers.models import Customer
from products.models import Product, UnitOfMeasure
from users.models import Organization, TenantMembership

from .box_opening import configure_box_opening, latest_opening_id, open_box
from .models import BoxOpening, InventoryBalance, InventorySaleLine, Purchase, PurchaseLine, StockMovement, Supplier
from .services import InventoryError, InventoryService


class BoxOpeningFixture:
    def setUp(self):
        super().setUp()
        self.org = Organization.objects.create(name='Cable tenant', slug='cable-tenant')
        roles = TenantMembership.BaseRole
        self.manager = self.user('manager', roles.ADMIN_MANAGER)
        self.sales = self.user('sales', roles.SALES)
        self.technician = self.user('technician', roles.TECHNICIAN)
        self.box = self.product('CABLE-BOX', 'Box', 100, 200)
        self.meter = self.product('CABLE-M', 'Meter', 1, 3)
        self.customer = Customer.objects.create(tenant=self.org, name='Cable customer')
        self.supplier = Supplier.objects.create(tenant=self.org, company_name='Cable supplier')
        self.rule = self.configure()
        self.receive(self.box, 10)

    def user(self, username, role):
        user = get_user_model().objects.create_user(username)
        TenantMembership.objects.create(tenant=self.org, user=user, base_role=role)
        return user

    def product(self, sku, unit_name, buying, selling, org=None):
        org = org or self.org
        unit, _ = UnitOfMeasure.objects.get_or_create(tenant=org, organization=org, name=unit_name)
        return Product.objects.create(
            tenant=org, organization=org, sku=sku, name=sku, sales_unit=unit,
            buying_price=buying, selling_price=selling, track_stock=True, quantity=0, stock=0,
        )

    def configure(self, **overrides):
        return configure_box_opening(**{
            'organization': self.org, 'actor': self.manager, 'box_id': self.box.pk,
            'meter_id': self.meter.pk, 'meters_per_box': 305, **overrides,
        })

    def receive(self, product, quantity):
        purchase = Purchase.objects.create(
            tenant=self.org, supplier=self.supplier, reference_number=str(uuid4()),
            purchase_date=date.today(), created_by=self.manager,
        )
        PurchaseLine.objects.create(
            purchase=purchase, product=product, quantity=quantity, unit_cost=100,
        )
        return InventoryService.confirm_purchase(organization=self.org, purchase_id=purchase.pk, actor=self.manager)

    def open(self, **overrides):
        return open_box(**{
            'organization': self.org, 'actor': self.sales, 'rule_id': self.rule.pk,
            'request_key': uuid4(), 'previous_opening_id': latest_opening_id(self.rule), **overrides,
        })

    def balance(self, product):
        return InventoryBalance.objects.get(product=product)

    def invoice(self, product, quantity):
        return BillingService.create_document(
            organization=self.org, created_by=self.manager, document_type='invoice', issue_date=date.today(),
            customer_id=self.customer.pk, status='issued', sale_pricing_category='standard',
            tax_rate=Decimal(0), items=[LineItemInput(product_id=product.pk, quantity=Decimal(quantity))],
        )

    def pay(self, product, quantity):
        invoice = self.invoice(product, quantity)
        BillingService.create_receipt_from_invoice(
            organization=self.org, created_by=self.manager, invoice_id=invoice.pk, amount_paid=invoice.total,
            payment_method='cash', payment_reference=f'CABLE-{invoice.pk}',
        )
        return invoice


class BoxOpeningTests(BoxOpeningFixture, TestCase):
    def test_receive_open_sell_and_open_again(self):
        key = uuid4()
        opening, created = self.open(request_key=key)
        self.assertTrue(created)
        self.assertEqual(opening.transferred_cost, Decimal(100))
        self.assertEqual(self.balance(self.box).quantity, 9)
        self.assertEqual(self.balance(self.meter).quantity, 305)
        self.assertEqual(set(opening.movements.values_list('product_id', 'quantity')), {
            (self.box.pk, -1), (self.meter.pk, 305),
        })
        self.assertEqual(self.open(request_key=key, previous_opening_id=None), (opening, False))
        self.pay(self.meter, 285)
        self.assertEqual(self.balance(self.meter).quantity, 20)
        with self.assertRaisesMessage(InventoryError, 'Use the remaining meters'):
            self.open()
        self.pay(self.meter, 20)
        self.assertEqual(sum(InventorySaleLine.objects.values_list('cost_total', flat=True)), Decimal(100))
        with self.assertRaisesMessage(InventoryError, 'Another opening was recorded'):
            self.open(previous_opening_id=None)
        self.open(actor=self.manager)
        self.assertEqual(self.balance(self.box).quantity, 8)
        self.assertEqual(self.balance(self.meter).quantity, 305)

    def test_linked_skus_reject_fractional_sales_and_invalid_receipts(self):
        for product in (self.box, self.meter):
            with self.subTest(product=product.sku), self.assertRaisesMessage(BillingServiceError, 'whole quantities'):
                self.invoice(product, '1.001')
        with self.assertRaisesMessage(InventoryError, 'Receive this box SKU in whole boxes'):
            self.receive(self.box, Decimal('0.5'))
        with self.assertRaisesMessage(InventoryError, 'Meter stock comes from opening a box'):
            self.receive(self.meter, 1)
        with self.assertRaisesMessage(InventoryError, 'Use box opening to increase stock'):
            InventoryService.adjust_stock(
                organization=self.org, product_id=self.meter.pk, actor=self.manager,
                quantity_delta=1, reason='manual_correction',
            )
        self.assertFalse(InventoryBalance.objects.filter(product=self.meter).exists())
        self.assertEqual(self.balance(self.box).quantity, 10)

    def test_denies_invalid_permissions_and_cross_tenant_rules(self):
        with self.assertRaises(PermissionDenied):
            self.open(actor=self.technician)
        with self.assertRaises(PermissionDenied):
            self.configure(actor=self.sales)
        other = Organization.objects.create(name='Other tenant', slug='other-cable-tenant')
        foreign_meter = self.product('OTHER-M', 'Meter', 1, 3, org=other)
        with self.assertRaises(PermissionDenied):
            self.configure(meter_id=foreign_meter.pk)
        TenantMembership.objects.create(tenant=other, user=self.sales, base_role=TenantMembership.BaseRole.SALES)
        with self.assertRaises(PermissionDenied):
            self.open(organization=other)
        self.assertFalse(BoxOpening.objects.exists())

    def test_second_movement_failure_rolls_back_both_balances(self):
        create = StockMovement.objects.create

        def fail_on_target(**kwargs):
            if kwargs['product'] == self.meter:
                raise RuntimeError('Synthetic ledger failure')
            return create(**kwargs)

        with patch.object(StockMovement.objects, 'create', side_effect=fail_on_target):
            with self.assertRaisesMessage(RuntimeError, 'Synthetic ledger failure'):
                self.open()
        self.assertFalse(BoxOpening.objects.exists())
        self.assertFalse(InventoryBalance.objects.filter(product=self.meter).exists())
        self.assertEqual(self.balance(self.box).quantity, 10)
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_sales_confirmation_requires_csrf_and_returns_to_cart(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.sales)
        url = reverse('inventory:box_opening_confirm', args=(self.rule.pk,))
        configure_url = reverse('inventory:box_opening_configure', args=(self.box.pk,))
        self.assertEqual(client.get(configure_url).status_code, 403)
        view = client.get(url)
        self.assertContains(view, 'Confirm opening')
        self.assertNotContains(view, 'transferred_cost')
        token = view.context['confirmation']
        self.assertFalse(BoxOpening.objects.exists())
        self.assertEqual(client.post(url, {'confirmation': token}).status_code, 403)
        csrf = client.cookies[settings.CSRF_COOKIE_NAME].value
        target = reverse('inventory:cart_detail', args=(1,))
        for _ in range(2):
            result = client.post(url, {'confirmation': token, 'next': target}, HTTP_X_CSRFTOKEN=csrf)
            self.assertRedirects(result, target, fetch_redirect_response=False)
        self.assertEqual(BoxOpening.objects.count(), 1)
        self.assertContains(client.get(url), 'Use the remaining meters')

    def test_catalog_and_cart_show_distinct_products(self):
        self.client.force_login(self.sales)
        cart = self.client.post(reverse('inventory:cart_create'), follow=True)
        self.assertContains(cart, self.box.sku)
        self.assertContains(cart, self.meter.sku)
        self.assertContains(cart, reverse('inventory:box_opening_confirm', args=(self.rule.pk,)))
        self.assertContains(cart, '10 Box in stock')


@skipUnlessDBFeature('has_select_for_update')
class BoxOpeningConcurrencyTests(BoxOpeningFixture, TransactionTestCase):
    def race(self, *operations):
        def execute(operation):
            close_old_connections()
            try:
                operation()
            except (InventoryError, BillingServiceError):
                return False
            finally:
                close_old_connections()
            return True

        with ThreadPoolExecutor(max_workers=len(operations)) as pool:
            return list(pool.map(execute, operations))

    def test_simultaneous_openings_post_once(self):
        self.assertCountEqual(
            self.race(lambda: self.open(previous_opening_id=None), lambda: self.open(previous_opening_id=None)),
            [True, False],
        )
        self.assertEqual(self.balance(self.box).quantity, 9)
        self.assertEqual(self.balance(self.meter).quantity, 305)
        self.assertEqual(BoxOpening.objects.count(), 1)

    def test_last_box_sale_and_opening_have_one_winner(self):
        self.pay(self.box, 9)
        self.assertCountEqual(self.race(lambda: self.pay(self.box, 1), self.open), [True, False])
        self.assertEqual(self.balance(self.box).quantity, 0)
