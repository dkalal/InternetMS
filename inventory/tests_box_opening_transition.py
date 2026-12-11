from datetime import date
from decimal import Decimal
from io import StringIO
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.http import QueryDict
from django.test import TestCase, override_settings
from django.urls import reverse

from audit.models import AuditLog
from billing.services import BillingService, LineItemInput
from products.models import Product
from users.permissions import membership_for

from .box_opening import open_box
from .box_opening_transition import transition_to_box_opening
from .models import Cart, ContainerAllocation, InventoryBalance, InventorySaleLine, StockContainer, StockMovement
from .services import CartService, InventoryError
from .tests_packaging_receipts import ReceiptFixture


class BoxOpeningTransitionTests(ReceiptFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.line(quantity='7')
        self.receive()
        first, second = StockContainer.objects.order_by('pk')[:2]
        self.paid_invoice = self.sell(100, packaging_version=self.product.packaging_version,
                                      container_selections=((first.pk, 100),))
        self.cart = Cart.objects.create(tenant=self.org, organization=self.org, created_by=self.actor)
        data = QueryDict('', mutable=True)
        data.update(product=self.product.pk, quantity='1', discount_amount='0',
                    sale_packaging=self.package.pk, sale_configuration=self.product.packaging_version,
                    **{f'container_{second.pk}': '305'})
        with override_settings(CART_COMMERCIAL_PACKAGING_ENABLED=True):
            self.line_snapshot = CartService.save_line(
                organization=self.org, actor=self.actor, membership=membership_for(self.actor, self.org),
                cart_id=self.cart.pk, data=data,
            )
        self.args = {
            'organization': self.org, 'actor': self.actor, 'meter_id': self.product.pk,
            'package_id': self.package.pk, 'expected_version': self.product.packaging_version,
            'expected_boxes': 6, 'expected_meters': 205, 'draft_ids': [self.cart.pk],
            'request_key': uuid4(), 'reason': 'Verified count for box opening',
        }

    def sell(self, quantity, **packaging):
        invoice = BillingService.create_document(
            organization=self.org, created_by=self.actor, document_type='invoice', issue_date=date.today(),
            customer_id=self.customer.pk, status='issued', sale_pricing_category='standard',
            tax_rate=Decimal(0), items=[LineItemInput(product_id=self.product.pk, quantity=Decimal(quantity), **packaging)],
        )
        BillingService.create_receipt_from_invoice(
            organization=self.org, created_by=self.actor, invoice_id=invoice.pk, amount_paid=invoice.total,
            payment_method='cash', payment_reference=f'TRANSITION-{invoice.pk}',
        )
        return invoice

    def test_transfers_value_preserves_history_and_sells_open_remainder_first(self):
        historical = self.paid_invoice.items.get()
        previous_value = InventoryBalance.objects.get(product=self.product).total_value
        rule = transition_to_box_opening(**self.args)
        self.assertEqual(transition_to_box_opening(**self.args).pk, rule.pk)
        with self.assertRaisesMessage(InventoryError, 'different transition'):
            transition_to_box_opening(**{**self.args, 'expected_meters': 204})
        self.product.refresh_from_db()
        self.assertFalse(self.product.packaging_enabled)
        self.assertEqual(self.product.sales_unit_id, self.base.pk)
        self.assertEqual(rule.box_product.sales_unit_id, self.box.pk)
        self.assertEqual(rule.box_product.selling_price, self.package.standard_price)
        self.assertEqual(rule.meters_per_box, 305)
        meter, box = (InventoryBalance.objects.get(product=product) for product in (self.product, rule.box_product))
        self.assertEqual((meter.quantity, box.quantity), (205, 6))
        self.assertEqual(meter.total_value + box.total_value, previous_value)
        transfer = StockMovement.objects.filter(batch_reference=f'BOX-TRANSFER-{rule.pk}')
        self.assertEqual(sum(move.quantity * move.unit_cost for move in transfer), 0)
        self.assertEqual(transfer.count(), 2)
        self.assertEqual(AuditLog.objects.filter(action='inventory.box_opening.transitioned').count(), 1)
        self.assertFalse(StockContainer.objects.filter(remaining_quantity__gt=0).exists())
        self.assertTrue(ContainerAllocation.objects.filter(billing_line=historical, base_quantity=100).exists())
        self.cart.refresh_from_db()
        self.line_snapshot.refresh_from_db()
        self.assertEqual(self.cart.status, Cart.Status.ABANDONED)
        self.assertEqual(self.line_snapshot.base_quantity, 305)
        self.assertFalse(self.line_snapshot.container_selections.exists())

        self.client.force_login(self.actor)
        url = self.client.post(reverse('inventory:cart_create')).url
        response = self.client.get(url, {'q': rule.box_product.sku})
        self.assertContains(response, 'Use the remaining 205 m')
        self.assertNotContains(response, 'Open one box')
        opening = dict(organization=self.org, actor=self.actor, rule_id=rule.pk,
                       request_key=uuid4(), previous_opening_id=None)
        with self.assertRaisesMessage(InventoryError, 'Use the remaining meters'):
            open_box(**opening)
        remaining_sale = self.sell(205)
        self.assertEqual(InventorySaleLine.objects.get(billing_line__document=remaining_sale).cost_total, meter.total_value)
        response = self.client.get(url, {'q': rule.box_product.sku})
        self.assertContains(response, 'Open one box')
        self.assertTrue(open_box(**opening)[1])
        meter.refresh_from_db()
        box.refresh_from_db()
        self.assertEqual((meter.quantity, box.quantity), (305, 5))

    def test_failed_count_and_permission_leave_draft_stock_and_catalog_unchanged(self):
        with self.assertRaises(PermissionDenied):
            transition_to_box_opening(**{**self.args, 'organization': self.other})
        with self.assertRaisesMessage(InventoryError, 'listed drafts'):
            transition_to_box_opening(**{**self.args, 'draft_ids': []})
        with self.assertRaisesMessage(InventoryError, 'reconciliation'):
            transition_to_box_opening(**{**self.args, 'expected_meters': 204})
        self.cart.refresh_from_db()
        self.assertEqual(self.cart.status, Cart.Status.DRAFT)
        self.assertEqual(self.line_snapshot.container_selections.count(), 1)
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, 2035)
        self.assertEqual(Product.objects.filter(tenant=self.org).count(), 1)

    def test_management_command_sets_tenant_scope_and_posts_once(self):
        output = StringIO()
        call_command(
            'transition_box_opening', '--tenant-id', str(self.org.pk), '--actor-id', str(self.actor.pk),
            '--meter-sku', self.product.sku, '--package-id', str(self.package.pk),
            '--packaging-version', str(self.product.packaging_version), '--boxes', '6', '--meters', '205',
            '--abandon-draft', str(self.cart.pk), '--request-key', str(self.args['request_key']),
            '--reason', self.args['reason'], '--apply', stdout=output,
        )
        self.assertIn('linked to', output.getvalue())
