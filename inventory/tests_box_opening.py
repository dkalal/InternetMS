from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import close_old_connections, connections
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse

from billing.models import BillingDocument
from billing.services import BillingService, BillingServiceError, LineItemInput
from customers.models import Customer
from products.models import Product, UnitOfMeasure
from users.models import Organization, TenantMembership

from .box_opening import configure_box_opening, latest_opening_id, open_box
from .box_opening_views import METER_PAGE_SIZE
from .models import BoxOpening, InventoryBalance, InventorySale, InventorySaleLine, Purchase, PurchaseLine, StockMovement, Supplier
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

    def test_fractional_invoice_created_before_linking_cannot_post(self):
        box = self.product('HISTORICAL-BOX', 'Box', 100, 200)
        meter = self.product('HISTORICAL-M', 'Meter', 1, 3)
        self.receive(box, 2)
        invoice = self.invoice(box, '0.50')
        self.configure(box_id=box.pk, meter_id=meter.pk)

        with self.assertRaisesMessage(BillingServiceError, 'whole quantities'):
            BillingService.create_receipt_from_invoice(
                organization=self.org, created_by=self.manager, invoice_id=invoice.pk,
                amount_paid=invoice.total, payment_method='cash', payment_reference='STALE-FRACTIONAL-BOX',
            )
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, BillingDocument.Status.ISSUED)
        self.assertFalse(BillingDocument.objects.filter(tenant=self.org, invoice=invoice).exists())
        self.assertEqual(self.balance(box).quantity, 2)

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
        self.assertContains(cart, '<dt>Sealed boxes</dt><dd>10</dd>', html=True)

    def test_stock_workspace_guides_setup_and_opening_for_the_allowed_roles(self):
        new_box = self.product('UNLINKED-BOX', 'Box', 100, 200)
        self.receive(new_box, 2)
        stock = reverse('inventory:stock_list')
        workspace = f'{stock}?state=box_opening'
        setup = reverse('inventory:box_opening_configure', args=[new_box.pk])
        confirm = reverse('inventory:box_opening_confirm', args=[self.rule.pk])

        self.client.force_login(self.manager)
        self.assertContains(self.client.get(stock), workspace)
        response = self.client.get(workspace)
        self.assertContains(response, setup)
        self.assertContains(response, confirm)
        self.assertNotContains(response, self.meter.sku)
        self.assertContains(self.client.get(setup), 'Link products')

        self.client.force_login(self.sales)
        response = self.client.get(workspace)
        self.assertNotContains(response, setup)
        self.assertNotContains(response, new_box.sku)
        self.assertContains(response, confirm)
        confirmation = self.client.get(confirm, {'next': workspace}).context['confirmation']
        self.assertRedirects(self.client.post(confirm, {'confirmation': confirmation, 'next': workspace}), workspace)

        self.client.force_login(self.technician)
        self.assertEqual(self.client.get(workspace).status_code, 403)

    def test_product_detail_guides_setup_and_shows_opening_for_both_linked_skus(self):
        box = self.product('DETAIL-BOX', 'Box', 100, 200)
        meter = self.product('DETAIL-M', 'Meter', 1, 3)
        box_detail = reverse('product-detail', args=[box.pk])
        meter_detail = reverse('product-detail', args=[meter.pk])
        setup = reverse('inventory:box_opening_configure', args=[box.pk])

        self.client.force_login(self.sales)
        self.assertNotContains(self.client.get(box_detail), 'Box opening')
        self.assertEqual(self.client.get(setup).status_code, 403)

        self.client.force_login(self.manager)
        self.assertContains(self.client.get(box_detail), f'href="{setup}"')
        self.assertNotContains(self.client.get(box_detail), 'Open one box')
        self.assertRedirects(self.client.post(setup, {'meter_sku': meter.sku, 'meters_per_box': '305'}), box_detail)
        link = self.client.get(box_detail).context['box_opening_rule']
        confirm = reverse('inventory:box_opening_confirm', args=[link.pk])

        self.client.force_login(self.sales)
        for url in (box_detail, meter_detail):
            response = self.client.get(url)
            self.assertContains(response, f'href="{confirm}"')
            self.assertContains(response, f'1 box ({box.sku}) adds 305 m to {meter.sku}.')
            self.assertNotContains(response, 'Link a meter SKU')

    def test_meter_picker_search_and_pagination_are_tenant_scoped(self):
        box = self.product('PICKER-BOX', 'Box', 100, 200)
        for index in range(METER_PAGE_SIZE + 1):
            self.product(f'SEARCH-M-{index:02}', 'Meter', 1, 3)
        stocked = self.product('SEARCH-M-STOCKED', 'Meter', 1, 3)
        self.receive(stocked, 1)
        self.product('SEARCH-M-SAME-UNIT', 'Box', 1, 3)
        other = Organization.objects.create(name='Another business', slug='another-picker-business')
        self.product('SEARCH-M-FOREIGN', 'Meter', 1, 3, org=other)
        url = reverse('inventory:box_opening_configure', args=[box.pk])
        params = {'meter_options': '1', 'q': 'search-m-'}

        self.client.force_login(self.sales)
        self.assertEqual(self.client.get(url, params).status_code, 403)

        self.client.force_login(self.manager)
        self.assertContains(self.client.get(url), '<select name="meter_sku"')
        first = self.client.get(url, params).json()
        self.assertEqual(len(first['results']), METER_PAGE_SIZE)
        self.assertTrue(first['more'])
        next_sku = f'SEARCH-M-{METER_PAGE_SIZE:02}'
        second = self.client.get(url, {**params, 'page': 2}).json()
        rows = {row['value']: row for row in second['results']}
        self.assertEqual(set(rows), {next_sku, 'SEARCH-M-STOCKED', 'SEARCH-M-SAME-UNIT'})
        self.assertFalse(rows[next_sku]['disabled'])
        self.assertTrue(rows['SEARCH-M-STOCKED']['disabled'])
        self.assertIn('Stock must be zero', rows['SEARCH-M-STOCKED']['text'])
        self.assertTrue(rows['SEARCH-M-SAME-UNIT']['disabled'])
        self.assertFalse(second['more'])
        self.assertEqual(self.client.get(url, {**params, 'q': next_sku}).json()['results'], [rows[next_sku]])

        invalid = self.client.post(url, {'meter_sku': next_sku, 'meters_per_box': '0'})
        self.assertContains(invalid, f'value="{next_sku}" selected')
        self.assertRedirects(self.client.post(url, {'meter_sku': next_sku, 'meters_per_box': '305'}),
                             reverse('product-detail', args=[box.pk]))

    def test_manual_quantity_respects_linked_meter_stock_and_whole_units(self):
        from .models import Cart
        from .services import CartService

        self.open()
        self.client.force_login(self.sales)
        cart = Cart.objects.create(tenant=self.org, organization=self.org, created_by=self.sales)
        CartService.adjust_line(organization=self.org, cart_id=cart.pk, product_id=self.meter.pk,
                                direction='add', actor=self.sales)
        line = cart.lines.get()
        url = reverse('inventory:cart_line_edit', args=[cart.pk, line.pk])
        payload = {'product': self.meter.pk, 'discount_amount': '0'}
        self.assertRedirects(self.client.post(url, {**payload, 'quantity': '285'}),
                             reverse('inventory:cart_detail', args=[cart.pk]))
        for quantity in ('1.50', '306'):
            self.assertTrue(self.client.post(url, {**payload, 'quantity': quantity}).context['form'].errors)
        line.refresh_from_db()
        self.assertEqual(line.quantity, Decimal('285'))
        self.assertEqual(self.balance(self.meter).quantity, Decimal('305'))


    def test_meter_search_shows_paired_stock_and_offers_opening_when_empty(self):
        self.client.force_login(self.sales)
        cart = self.client.post(reverse('inventory:cart_create'))
        url = cart.url + '?q=CABLE-M'
        confirm_url = reverse('inventory:box_opening_confirm', args=(self.rule.pk,))
        response = self.client.get(url)
        self.assertContains(response, 'Sealed boxes')
        self.assertContains(response, 'Out of stock')
        self.assertContains(response, confirm_url)
        self.assertNotContains(response, f'data-pos-product-card="{self.box.pk}"')
        self.open()
        response = self.client.get(url)
        self.assertContains(response, '305 m')
        self.assertNotContains(response, confirm_url)

    def test_invoice_issued_before_link_cannot_sell_a_fraction_of_a_box(self):
        box = self.product('OLD-BOX', 'Box', 100, 200)
        meter = self.product('OLD-M', 'Meter', 1, 3)
        self.receive(box, 2)
        invoice = self.invoice(box, '1.5')
        self.configure(box_id=box.pk, meter_id=meter.pk)
        with self.assertRaisesMessage((InventoryError, BillingServiceError), 'whole quantities'):
            BillingService.create_receipt_from_invoice(
                organization=self.org, created_by=self.manager, invoice_id=invoice.pk,
                amount_paid=invoice.total, payment_method='cash', payment_reference='OLD-BOX-PAYMENT',
            )
        self.assertEqual(self.balance(box).quantity, 2)
        self.assertFalse(InventoryBalance.objects.filter(product=meter).exists())
        self.assertFalse(InventorySale.objects.get(invoice=invoice).stock_deducted)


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
                connections.close_all()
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
