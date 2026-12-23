from decimal import Decimal
from uuid import uuid4
from django.test import TestCase
from django.core.management import call_command
from django.core.management.base import CommandError
from django.core.exceptions import PermissionDenied
from billing.services import BillingService, BillingServiceError
from .tests_box_opening import BoxOpeningFixture, BoxOpeningConcurrencyTests
from .models import CableRoll, InventorySaleLine, BoxOpening, InventoryBalance
from .services import InventoryError


class ContinuousCableTests(BoxOpeningFixture, TestCase):
    def test_continuous_acceptance_and_smallest_sufficient_roll(self):
        first, _ = self.open()
        self.pay(self.meter, 300)
        self.assertEqual(CableRoll.objects.get(opening=first).remaining_meters, 5)
        second, _ = self.open(requested_meters=10)
        self.pay(self.meter, 10)
        self.assertEqual(list(CableRoll.objects.order_by('pk').values_list('remaining_meters', flat=True)), [5, 295])
        invoice = self.pay(self.meter, 4)
        self.assertEqual(InventorySaleLine.objects.get(billing_line__document=invoice).cable_roll.opening_id, first.pk)
        self.assertEqual(list(CableRoll.objects.order_by('pk').values_list('remaining_meters', flat=True)), [1, 295])
        self.assertEqual(self.balance(self.meter).quantity, 296)

    def test_no_split_and_failed_payment_is_atomic(self):
        self.open()
        self.pay(self.meter, 300)
        self.open(requested_meters=10)
        self.pay(self.meter, 10)
        invoice = self.invoice(self.meter, 300)
        with self.assertRaisesMessage(BillingServiceError, 'No single roll'):
            BillingService.create_receipt_from_invoice(organization=self.org, created_by=self.manager,
                invoice_id=invoice.pk, amount_paid=invoice.total, payment_method='cash')
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, 'issued')
        self.assertEqual(self.balance(self.meter).quantity, 300)
        self.assertFalse(invoice.receipts.exists())

    def test_open_confirmation_checks_length_and_retry_payload(self):
        self.open()
        self.pay(self.meter, 300)
        with self.assertRaisesMessage(InventoryError, 'existing roll'):
            self.open(requested_meters=4)
        for quantity in (0, -1, 306, Decimal('1.5')):
            with self.subTest(quantity=quantity), self.assertRaises(InventoryError):
                self.open(requested_meters=quantity)
        key = uuid4()
        opening, _ = self.open(request_key=key, requested_meters=10)
        self.assertEqual(self.open(request_key=key, requested_meters=10), (opening, False))
        with self.assertRaises(InventoryError):
            self.open(request_key=key, requested_meters=11)
        self.assertEqual(BoxOpening.objects.count(), 2)

    def test_each_roll_uses_own_cost_and_final_rounding(self):
        first, _ = self.open()
        self.pay(self.meter, 300)
        balance = self.balance(self.box)
        balance.average_cost = Decimal('200.123456')
        balance.save()
        second, _ = self.open(requested_meters=10)
        self.pay(self.meter, 10)
        self.pay(self.meter, 5)
        first_roll = CableRoll.objects.get(opening=first)
        self.assertEqual(first_roll.remaining_cost, 0)
        self.assertEqual(sum(first_roll.sales.values_list('cost_total', flat=True)), Decimal('100'))
        self.pay(self.meter, 295)
        second_roll = CableRoll.objects.get(opening=second)
        self.assertEqual(second_roll.remaining_cost, 0)
        self.assertEqual(sum(second_roll.sales.values_list('cost_total', flat=True)), Decimal('200.12'))
        self.assertEqual(self.balance(self.meter).quantity, 0)

    def test_unproven_balance_fails_closed_and_audit_reports(self):
        self.open()
        CableRoll.objects.all().delete()
        with self.assertRaisesMessage(BillingServiceError, 'Count and reconcile'):
            self.pay(self.meter, 1)
        with self.assertRaisesMessage(CommandError, 'physical counting'):
            call_command('audit_cable_rolls', fail_on_drift=True)

    def test_payment_retry_retains_roll_and_cost(self):
        self.open()
        invoice = self.pay(self.meter, 10)
        before = list(CableRoll.objects.values_list('remaining_meters', 'remaining_cost'))
        BillingService.create_receipt_from_invoice(organization=self.org, created_by=self.manager,
            invoice_id=invoice.pk, amount_paid=invoice.total, payment_method='cash', payment_reference=f'CABLE-{invoice.pk}')
        self.assertEqual(before, list(CableRoll.objects.values_list('remaining_meters', 'remaining_cost')))
        self.assertEqual(InventorySaleLine.objects.filter(billing_line__document=invoice).count(), 1)

    def test_sale_permission_and_foreign_tenant_fail_without_mutation(self):
        from users.models import Organization
        self.open()
        invoice = self.invoice(self.meter, 10)
        for actor, organization, error in (
            (self.technician, self.org, PermissionDenied),
            (self.manager, Organization.objects.create(name='Foreign', slug='foreign-roll'), PermissionDenied),
        ):
            with self.subTest(actor=actor.pk, organization=organization.pk), self.assertRaises(error):
                BillingService.create_receipt_from_invoice(organization=organization, created_by=actor,
                    invoice_id=invoice.pk, amount_paid=invoice.total, payment_method='cash')
        self.assertEqual(CableRoll.objects.get().remaining_meters, 305)
        self.assertFalse(invoice.receipts.exists())

    def backfill(self):
        from importlib import import_module
        from types import SimpleNamespace
        from django.apps import apps
        import_module('inventory.migrations.0025_continuous_cable_rolls').backfill_current_rolls(
            apps, SimpleNamespace(connection=SimpleNamespace(alias='default')))

    def test_backfill_proven_current_balance_preserves_posted_history(self):
        opening, _ = self.open()
        self.pay(self.meter, 300)
        InventorySaleLine.objects.update(cable_roll=None)
        CableRoll.objects.all().delete()
        history = list(InventorySaleLine.objects.values_list('pk', 'cost_total'))
        self.backfill()
        roll = CableRoll.objects.get()
        self.assertEqual(roll.opening_id, opening.pk)
        self.assertEqual(roll.remaining_meters, 5)
        self.assertEqual(roll.remaining_cost, Decimal('1.64'))
        self.assertEqual(history, list(InventorySaleLine.objects.values_list('pk', 'cost_total')))
        self.assertFalse(InventorySaleLine.objects.filter(cable_roll__isnull=False).exists())

    def test_backfill_does_not_guess_changed_ledger_or_unproven_stock(self):
        from .models import StockMovement
        self.open()
        CableRoll.objects.all().delete()
        StockMovement.objects.filter(product=self.meter).update(balance_after=304)
        self.backfill()
        self.assertFalse(CableRoll.objects.exists())
        self.assertEqual(self.balance(self.meter).quantity, 305)

    def test_confirm_view_preserves_length_and_rejects_invalid_or_fitting_requests(self):
        from django.urls import reverse
        self.open()
        self.pay(self.meter, 300)
        self.client.force_login(self.sales)
        url = reverse('inventory:box_opening_confirm', args=[self.rule.pk])
        for value in ('4', '1.5', '-10', '9' * 5000):
            token = self.client.get(url).context['confirmation']
            response = self.client.post(url, {'confirmation': token, 'requested_meters': value})
            self.assertEqual(response.status_code, 400)
        token = self.client.get(url, {'requested_meters': '10'}).context['confirmation']
        response = self.client.post(url, {'confirmation': token, 'requested_meters': '10'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(list(CableRoll.objects.order_by('pk').values_list('remaining_meters', flat=True)), [5, 305])

    def test_cable_sale_authorization_rejects_inactive_and_unaudited_support(self):
        from users.models import TenantMembership
        self.open()
        invoice = self.invoice(self.meter, 10)
        superuser = self.user('cable-super', TenantMembership.BaseRole.SUPER_ADMIN)
        self.sales.is_active = False
        self.sales.save(update_fields=['is_active'])
        for actor in (self.sales, superuser):
            with self.subTest(actor=actor.pk), self.assertRaises(PermissionDenied):
                BillingService.create_receipt_from_invoice(organization=self.org, created_by=actor,
                    invoice_id=invoice.pk, amount_paid=invoice.total, payment_method='cash')
        self.assertEqual(CableRoll.objects.get().remaining_meters, 305)
        self.assertFalse(invoice.receipts.exists())

    def test_populated_roll_schema_cannot_be_reversed(self):
        from importlib import import_module
        from types import SimpleNamespace
        from django.apps import apps
        from django.db.migrations.exceptions import IrreversibleError
        migration = import_module('inventory.migrations.0025_continuous_cable_rolls')
        editor = SimpleNamespace(connection=SimpleNamespace(alias='default'))
        migration.reverse_unused_rolls(apps, editor)
        self.open()
        with self.assertRaisesMessage(IrreversibleError, 'Cable roll history exists'):
            migration.reverse_unused_rolls(apps, editor)
        self.assertEqual(CableRoll.objects.count(), 1)

    def test_pre_link_fractional_invoice_fails_before_posting(self):
        box = self.product('LEGACY-BOX', 'Box', 100, 200)
        meter = self.product('LEGACY-METER', 'Meter', 1, 3)
        self.receive(box, 2)
        invoice = self.invoice(box, '0.5')
        self.configure(box_id=box.pk, meter_id=meter.pk)
        with self.assertRaisesMessage(BillingServiceError, 'whole quantities'):
            BillingService.create_receipt_from_invoice(organization=self.org, created_by=self.manager,
                invoice_id=invoice.pk, amount_paid=invoice.total, payment_method='cash')
        self.assertEqual(self.balance(box).quantity, 2)
        self.assertFalse(invoice.receipts.exists())


class ContinuousCableConcurrencyTests(BoxOpeningConcurrencyTests):
    def test_competing_sales_use_one_roll_without_overdraw(self):
        self.open()
        invoices = [self.invoice(self.meter, 200) for _ in range(2)]
        def pay(invoice):
            BillingService.create_receipt_from_invoice(organization=self.org, created_by=self.manager,
                invoice_id=invoice.pk, amount_paid=invoice.total, payment_method='cash')
        self.assertCountEqual(self.race(lambda: pay(invoices[0]), lambda: pay(invoices[1])), [True, False])
        self.assertEqual(self.balance(self.meter).quantity, 105)
        self.assertEqual(CableRoll.objects.get().remaining_meters, 105)

    def test_concurrent_same_payment_reference_posts_once(self):
        self.open()
        invoice = self.invoice(self.meter, 300)
        def pay():
            BillingService.create_receipt_from_invoice(organization=self.org, created_by=self.manager,
                invoice_id=invoice.pk, amount_paid=invoice.total, payment_method='cash',
                payment_reference='RETRY-SAME-CABLE-PAYMENT')
        self.assertEqual(self.race(pay, pay), [True, True])
        self.assertEqual(self.balance(self.meter).quantity, 5)
        self.assertEqual(CableRoll.objects.get().remaining_meters, 5)
        self.assertEqual(invoice.receipts.count(), 1)

    def test_concurrent_same_opening_key_creates_one_roll(self):
        key = uuid4()
        def opening():
            self.open(request_key=key, previous_opening_id=None)
        self.assertEqual(self.race(opening, opening), [True, True])
        self.assertEqual(CableRoll.objects.count(), 1)
        self.assertEqual(self.balance(self.box).quantity, 9)


class CableSplitTests(BoxOpeningFixture, TestCase):
    def test_pos_split_sale_and_receipt_preserve_both_cuts(self):
        from django.http import QueryDict
        from django.urls import reverse
        from .models import Cart
        from .services import CartService

        first, _ = self.open()
        self.pay(self.meter, 300)
        second, _ = self.open(requested_meters=10)
        cart = Cart.objects.create(tenant=self.org, organization=self.org, created_by=self.manager,
                                   customer=self.customer)
        data = QueryDict('', mutable=True)
        data.update(product=str(self.meter.pk), quantity='15', discount_amount='0', cable_pieces='5 + 5 + 5')
        CartService.save_line(organization=self.org, cart_id=cart.pk, data=data, actor=self.manager)
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(reverse('inventory:cart_detail', args=[cart.pk])), '5 m + 5 m + 5 m')
        receipt = CartService.checkout(organization=self.org, cart_id=cart.pk, actor=self.manager,
                                       payment_method='cash', cash_received=Decimal('100'))
        line = receipt.invoice.items.get()
        self.assertEqual(line.cable_pieces, [5, 5, 5])
        posted = InventorySaleLine.objects.get(billing_line=line)
        self.assertEqual(posted.cable_roll.opening_id, first.pk)
        self.assertEqual([piece["opening_id"] for piece in posted.cable_piece_sources], [first.pk, second.pk, second.pk])
        self.assertEqual(list(CableRoll.objects.order_by('pk').values_list('remaining_meters', flat=True)), [0, 295])
        self.assertContains(self.client.get(reverse('billing:receipt_print', args=[receipt.pk])), '5 m + 5 m + 5 m')

    def test_split_payment_fails_when_one_piece_is_longer_than_every_roll(self):
        from billing.services import LineItemInput
        from django.utils import timezone

        self.open()
        self.pay(self.meter, 300)
        invoice = BillingService.create_document(
            organization=self.org, created_by=self.manager, document_type='invoice',
            status='issued', issue_date=timezone.localdate(), customer_id=self.customer.pk,
            items=[LineItemInput(product_id=self.meter.pk, quantity=Decimal(10), cable_pieces=(4, 6))],
        )
        with self.assertRaisesMessage(BillingServiceError, 'Opened rolls cannot supply'):
            BillingService.create_receipt_from_invoice(
                organization=self.org, created_by=self.manager, invoice_id=invoice.pk,
                amount_paid=invoice.total, payment_method='cash',
            )
        self.assertFalse(invoice.receipts.exists())
        self.assertEqual(CableRoll.objects.get().remaining_meters, 5)
