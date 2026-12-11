from decimal import Decimal

from django.http import QueryDict
from django.test import TestCase, override_settings
from django.urls import reverse

from billing.models import BillingDocument
from products.models import Product
from users.permissions import membership_for

from .models import Cart, InventoryBalance, StockContainer, StockMovement
from .services import CartService, InventoryError
from .tests_packaging_receipts import ReceiptFixture


class DisabledCartPackagingTests(ReceiptFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.line()
        self.receive()
        self.client.force_login(self.actor)
        self.container = StockContainer.objects.order_by('pk').first()
        self.data = {
            'product': str(self.product.pk), 'quantity': '1', 'discount_amount': '0',
            'sale_packaging': str(self.package.pk),
            'sale_configuration': str(self.product.packaging_version),
            f'container_{self.container.pk}': '305',
        }
        self.membership = membership_for(self.actor, self.org)

    def test_workspace_hides_packaging_and_rejects_old_forms_without_creating_drafts(self):
        url = self.client.post(reverse('inventory:cart_create')).url
        catalog = self.client.get(url, {'q': self.product.sku})
        self.assertNotContains(catalog, 'Select unit and pieces')
        self.assertNotContains(catalog, f'data-pos-product-card="{self.product.pk}"')
        picker = self.client.get(url, {'line': 1, 'product': self.product.pk})
        self.assertNotContains(picker, 'name="sale_packaging"')
        self.assertNotContains(picker, 'data-piece-review')
        self.assertNotContains(picker, 'packaging-admin.js')

        for action in ({}, {'review_selling_unit': '1'}, {'suggest_pieces': '1'}):
            with self.subTest(action=action):
                response = self.client.post(url, {'workspace_action': 'line', **self.data, **action})
                self.assertEqual(response.status_code, 422)
        self.assertEqual(self.client.post(url, {
            'workspace_action': 'add', 'product': self.product.pk,
        }).status_code, 422)
        self.assertFalse(Cart.objects.exists())

    def test_saved_cart_rejects_create_adjust_and_packaging_payload_on_ordinary_line(self):
        cart = Cart.objects.create(tenant=self.org, organization=self.org, created_by=self.actor)
        create = reverse('inventory:cart_line_create', args=[cart.pk])
        adjust = reverse('inventory:cart_line_adjust', args=[cart.pk])
        self.assertNotContains(self.client.get(create, {'product': self.product.pk}), 'Physical pieces')
        response = self.client.post(create, self.data)
        self.assertContains(response, 'Use the product and quantity fields')
        response = self.client.post(adjust, {'product': self.product.pk, 'direction': 'add'},
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest', HTTP_ACCEPT='application/json')
        self.assertEqual(response.status_code, 422)
        self.assertNotIn('redirect_url', response.json())
        ordinary = Product.objects.create(
            tenant=self.org, organization=self.org, name='Ordinary cable', sku='STANDARD-CABLE',
            sales_unit=self.base, quantity=10, stock=10, buying_price=1, selling_price=3,
        )
        response = self.client.post(create, {**self.data, 'product': ordinary.pk})
        self.assertContains(response, 'Use the product and quantity fields')
        self.assertFalse(cart.lines.exists())

    def test_existing_draft_preserves_snapshots_and_allows_removal(self):
        cart = Cart.objects.create(tenant=self.org, organization=self.org, created_by=self.actor)
        values = dict(organization=self.org, cart_id=cart.pk, actor=self.actor, membership=self.membership)
        data = QueryDict('', mutable=True)
        data.update(self.data)
        with override_settings(CART_COMMERCIAL_PACKAGING_ENABLED=True):
            line = CartService.save_line(data=data, **values)

        response = self.client.get(reverse('inventory:cart_detail', args=[cart.pk]))
        self.assertContains(response, 'Unavailable for sale. Remove this item to continue.')
        self.assertContains(response, 'Saved price')
        self.assertNotContains(response, 'data-pos-convert')
        edit = reverse('inventory:cart_line_edit', args=[cart.pk, line.pk])
        self.assertNotContains(self.client.get(edit), 'name="sale_packaging"')
        self.assertNotContains(self.client.post(edit, {**self.data, 'quantity': '2'}), 'data-piece-review')

        for target in ('quotation', 'invoice'):
            with self.subTest(target=target), self.assertRaisesMessage(InventoryError, 'Remove unavailable items'):
                CartService.convert(target=target, **values)
        with self.assertRaisesMessage(InventoryError, 'Remove unavailable items'):
            CartService.checkout(payment_method='cash', cash_received=Decimal('2000'), **values)
        line.refresh_from_db()
        self.assertEqual((line.quantity, line.base_quantity, line.packaging_id), (1, 305, self.package.pk))
        self.assertEqual(line.container_selections.get().container_id, self.container.pk)
        self.assertFalse(BillingDocument.objects.filter(tenant=self.org).exists())
        before = StockMovement.objects.count()
        self.client.post(reverse('inventory:cart_line_delete', args=[cart.pk, line.pk]))
        self.assertFalse(cart.lines.exists())
        self.assertEqual(StockMovement.objects.count(), before)
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, 3050)
