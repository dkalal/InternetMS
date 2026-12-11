import json
from datetime import date
from decimal import Decimal
from unittest.mock import patch
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from billing.models import BillingDocument
from billing.services import BillingService, BillingServiceError, LineItemInput
from .models import InventoryBalance, StockContainer, ContainerAllocation, StockMovement
from .services import InventoryService, InventoryError
from .tests_packaging_receipts import ReceiptFixture
from .packaging_sales import sale_snapshot, suggest, replace_selections


@override_settings(CART_COMMERCIAL_PACKAGING_ENABLED=True)
@patch('products.packaging.workflows_ready', return_value=True)
class PackagingSaleTests(ReceiptFixture, TestCase):
    def setUp(self):
        super().setUp()
        with patch('products.packaging.workflows_ready', return_value=True):
            self.line()
            self.receive()

    def test_cart_line_reports_invalid_container_payload(self, ready):
        from django import forms
        from .forms import CartLineForm

        with patch('inventory.packaging_transport.expand_fields', side_effect=forms.ValidationError('Invalid payload')):
            form = CartLineForm(data={'product': str(self.product.pk), 'quantity': '1'}, organization=self.org)
        self.assertFalse(form.is_valid())
        self.assertIn('Invalid payload', str(form.non_field_errors()))

    def test_cart_line_reports_packaging_validation_error(self, ready):
        from django import forms
        from .forms import CartLineForm

        form = CartLineForm(data={'product': str(self.product.pk), 'quantity': '1'}, organization=self.org)
        with patch('inventory.packaging_sales.sale_snapshot', side_effect=forms.ValidationError('Invalid packaging')):
            self.assertFalse(form.is_valid())
        self.assertIn('Invalid packaging', str(form.non_field_errors()))

    def test_cart_piece_review_previews_and_saves_the_new_total(self, ready):
        from .models import Cart

        self.client.force_login(self.actor)
        cart = Cart.objects.create(tenant=self.org, organization=self.org, created_by=self.actor)
        add = reverse('inventory:cart_line_create', args=[cart.pk])
        piece = StockContainer.objects.order_by('pk').first()
        data = {'product': self.product.pk, 'quantity': '25', 'discount_amount': '0',
                'sale_configuration': self.product.packaging_version,
                'container_payload': json.dumps({f'container_{piece.pk}': '25'})}
        self.assertEqual(self.client.post(add, data).status_code, 302)
        line = cart.lines.get()
        edit = reverse('inventory:cart_line_edit', args=[cart.pk, line.pk])
        self.assertContains(self.client.get(edit), 'New total quantity')

        data['quantity'] = '40'
        invalid = self.client.post(edit, data)
        self.assertContains(invalid, 'Allocate 15 more')
        preview = self.client.post(edit, {**data, 'suggest_pieces': '1'})
        self.assertContains(preview, 'Review the suggested pieces')
        self.assertEqual(Decimal(preview.context['form'][f'container_{piece.pk}'].value()), Decimal('40'))
        line.refresh_from_db()
        self.assertEqual(line.quantity, Decimal('25'))
        self.assertEqual(line.container_selections.get().base_quantity, Decimal('25'))

        data['container_payload'] = json.dumps({f'container_{piece.pk}': '40'})
        for _ in range(2):
            self.assertEqual(self.client.post(edit, data).status_code, 302)
        self.assertEqual(cart.lines.get().quantity, Decimal('40'))
        self.assertEqual(line.container_selections.get().base_quantity, Decimal('40'))
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, Decimal('3050'))
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_additional_piece_suggestion_accounts_for_existing_cart_allocations(self, ready):
        from .models import Cart

        self.client.force_login(self.actor)
        cart = Cart.objects.create(tenant=self.org, organization=self.org, created_by=self.actor)
        url = reverse('inventory:cart_line_create', args=[cart.pk])
        first, second = list(StockContainer.objects.order_by('pk')[:2])
        data = {'product': self.product.pk, 'quantity': '300', 'discount_amount': '0',
                'sale_configuration': self.product.packaging_version,
                'container_payload': json.dumps({f'container_{first.pk}': '300'})}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertContains(self.client.get(url, {'product': self.product.pk}), 'Edit quantity')
        data.update(quantity='20', container_payload=json.dumps({f'container_{first.pk}': '20'}))
        self.assertContains(self.client.post(url, data), 'This piece has 5 available')
        preview = self.client.post(url, {**data, 'suggest_pieces': '1'})
        self.assertEqual(cart.lines.get().quantity, Decimal('300'))
        self.assertEqual(Decimal(preview.context['form'][f'container_{first.pk}'].value()), Decimal('5'))
        self.assertEqual(Decimal(preview.context['form'][f'container_{second.pk}'].value()), Decimal('15'))
        data['container_payload'] = json.dumps({f'container_{first.pk}': '5', f'container_{second.pk}': '15'})
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302, response.context['form'].errors if response.context else '')
        line = cart.lines.get()
        self.assertEqual(line.quantity, Decimal('320'))
        self.assertEqual(dict(line.container_selections.values_list('container_id', 'base_quantity')),
                         {first.pk: Decimal('305'), second.pk: Decimal('15')})
        adjust = reverse('inventory:cart_line_adjust', args=[cart.pk])
        self.assertEqual(self.client.post(adjust, {
            'product': self.product.pk, 'line_id': line.pk, 'direction': 'increase',
        }).status_code, 302)
        line.refresh_from_db()
        self.assertEqual(line.quantity, Decimal('321'))
        self.assertEqual(dict(line.container_selections.values_list('container_id', 'base_quantity')),
                         {first.pk: Decimal('305'), second.pk: Decimal('16')})

    def test_piece_suggestion_on_new_sale_does_not_create_a_cart(self, ready):
        from .models import Cart

        self.client.force_login(self.actor)
        workspace = self.client.post(reverse('inventory:cart_create')).url
        preview = self.client.post(workspace, {
            'workspace_action': 'line', 'suggest_pieces': '1', 'product': self.product.pk,
            'quantity': '2', 'sale_packaging': self.package.pk,
            'sale_configuration': self.product.packaging_version, 'discount_amount': '0',
        })
        self.assertContains(preview, 'Review the suggested pieces')
        selections = [Decimal(field.value()) for field in preview.context['form'].container_fields if field.value()]
        self.assertEqual(selections, [Decimal('305'), Decimal('305')])
        self.assertFalse(Cart.objects.exists())
        self.assertEqual(StockContainer.objects.filter(state='sealed').count(), 10)

    def test_review_reloads_current_packaging_configuration(self, ready):
        from products.packaging import PackagingService
        from .models import Cart

        self.client.force_login(self.actor)
        cart = Cart.objects.create(tenant=self.org, organization=self.org, created_by=self.actor)
        url = reverse('inventory:cart_line_create', args=[cart.pk])
        piece = StockContainer.objects.order_by('pk').first()
        data = {'product': self.product.pk, 'quantity': '1', 'sale_packaging': self.package.pk,
                'sale_configuration': self.product.packaging_version, 'discount_amount': '0',
                f'container_{piece.pk}': '305'}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        line = cart.lines.get()
        edit = reverse('inventory:cart_line_edit', args=[cart.pk, line.pk])
        PackagingService.update_prices(organization=self.org, actor=self.actor, product_id=self.product.pk,
            packaging_id=self.package.pk, prices={'standard_price': '950'})
        self.assertContains(self.client.post(edit, data), 'Product configuration changed')
        line.refresh_from_db()
        self.assertEqual(line.unit_price, Decimal('900'))
        self.product.refresh_from_db()
        self.assertEqual(self.client.get(edit).context['form']['sale_configuration'].value(),
                         self.product.packaging_version)
        data['sale_configuration'] = self.product.packaging_version
        self.assertEqual(self.client.post(edit, data).status_code, 302)
        line.refresh_from_db()
        self.assertEqual(line.unit_price, Decimal('950'))

    def invoice(self, quantity, package=False, selections=None):
        snapshot = sale_snapshot(organization=self.org, product=self.product,
            packaging_id=self.package.pk if package else None, quantity=quantity, version=self.product.packaging_version)
        from types import SimpleNamespace
        candidate = SimpleNamespace(product_id=self.product.pk, packaging_id=self.package.pk if package else None, **snapshot)
        selected = selections if selections is not None else suggest(organization=self.org, line=candidate)
        return BillingService.create_document(organization=self.org, created_by=self.actor,
            document_type='invoice', customer_id=self.customer.pk, status='issued', issue_date=date.today(),
            sale_pricing_category='standard', tax_rate=Decimal('0'), items=[LineItemInput(
                product_id=self.product.pk, quantity=Decimal(quantity), product_packaging_id=self.package.pk if package else None,
                packaging_version=self.product.packaging_version, container_selections=tuple(selected))])

    def pay(self, invoice):
        return BillingService.create_receipt_from_invoice(organization=self.org, created_by=self.actor,
            invoice_id=invoice.pk, amount_paid=invoice.total, payment_method='cash', payment_reference=f'PACK-{invoice.pk}')

    def test_boxes_then_cuts_and_retry(self, ready):
        invoice = self.invoice('2', package=True)
        self.assertEqual(invoice.items.get().unit_snapshot, 'Box')
        self.assertEqual(invoice.items.get().base_quantity, Decimal('610'))
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, Decimal('3050'))
        receipt = self.pay(invoice)
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, Decimal('2440'))
        self.assertEqual(StockContainer.objects.filter(state='sealed').count(), 8)
        self.assertEqual(self.pay(invoice).pk, receipt.pk)
        self.pay(self.invoice('50'))
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, Decimal('2390'))
        self.assertEqual(StockContainer.objects.get(state='opened').remaining_quantity, Decimal('255'))
        self.pay(self.invoice('300'))
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, Decimal('2090'))
        self.assertEqual(StockContainer.objects.filter(state='sealed').count(), 6)
        self.assertEqual(StockContainer.objects.get(state='opened').remaining_quantity, Decimal('260'))
        self.assertEqual(ContainerAllocation.objects.count(), 5)

    def test_stale_piece_fails_payment_without_substitution(self, ready):
        first = self.invoice('1', package=True)
        stale = self.invoice('1', package=True)
        self.pay(first)
        before = BillingDocument.objects.filter(document_type='receipt').count()
        with self.assertRaises((InventoryError, BillingServiceError)):
            self.pay(stale)
        self.assertEqual(BillingDocument.objects.filter(document_type='receipt').count(), before)
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, Decimal('2745'))

    def test_package_revenue_is_compared_per_base_unit(self, ready):
        from products.packaging import PackagingService
        PackagingService.update_prices(organization=self.org, actor=self.actor, product_id=self.product.pk,
            packaging_id=self.package.pk, prices={'standard_price': '306'})
        self.product.refresh_from_db()
        invoice = self.invoice('1', package=True)
        self.assertEqual(invoice.items.get().unit_price, Decimal('306'))
        self.pay(invoice)
        self.assertEqual(ContainerAllocation.objects.get().cost_total, Decimal('305'))

    def test_foreign_container_rejected_without_document(self, ready):
        before = BillingDocument.objects.count()
        with self.assertRaises(BillingServiceError):
            self.invoice('1', package=True, selections=[(999999999, Decimal('305'))])
        self.assertEqual(BillingDocument.objects.count(), before)

    def test_cart_rejects_missing_or_invalid_physical_selections_without_mutation(self, ready):
        from django.http import QueryDict
        from users.permissions import membership_for
        from .models import Cart
        from .services import CartService

        cart = Cart.objects.create(tenant=self.org, organization=self.org, created_by=self.actor)
        membership = membership_for(self.actor, self.org)
        for payload, message in (
            ({}, 'Review and select physical pieces'),
            ({'container_payload': '{'}, 'Physical-piece form data is invalid'),
        ):
            with self.subTest(payload=payload):
                data = QueryDict('', mutable=True)
                data.update(product=str(self.product.pk), quantity='1', discount_amount='0',
                            sale_packaging=str(self.package.pk),
                            sale_configuration=str(self.product.packaging_version), **payload)
                with self.assertRaisesMessage(ValidationError, message):
                    CartService.save_line(organization=self.org, cart_id=cart.pk, data=data,
                                          actor=self.actor, membership=membership)
                self.assertFalse(cart.lines.exists())
                self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, Decimal('3050'))

    def test_mixed_unit_cart_uses_base_threshold_and_independent_package_price(self, ready):
        from django.http import QueryDict
        from users.permissions import membership_for
        from products.models import Product
        from .models import Cart
        from .services import CartService
        Product.objects.unscoped().filter(pk=self.product.pk).update(allow_wholesale=True, wholesale_min_quantity=610, wholesale_price=Decimal('2'))
        self.product.refresh_from_db()
        cart = Cart.objects.create(tenant=self.org, organization=self.org, created_by=self.actor,
            customer=self.customer, sale_pricing_category='wholesale')
        containers = list(StockContainer.objects.order_by('pk'))
        def save(quantity, package, selected):
            data = QueryDict('', mutable=True)
            data.update(product=str(self.product.pk), quantity=quantity, discount_amount='0',
                sale_packaging=str(self.package.pk) if package else '', sale_configuration=str(self.product.packaging_version))
            for container, amount in selected:
                data[f'container_{container.pk}'] = str(amount)
            return CartService.save_line(organization=self.org, cart_id=cart.pk, data=data,
                actor=self.actor, membership=membership_for(self.actor, self.org))
        box = save('1', True, [(containers[0], 305)])
        self.assertEqual(box.unit_price, Decimal('900'))
        base = save('305', False, [(containers[1], 305)])
        box.refresh_from_db()
        self.assertEqual(box.unit_price, Decimal('700'))
        self.assertEqual(base.unit_price, Decimal('2'))
        self.assertEqual(cart.lines.count(), 2)
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, Decimal('3050'))
        invoice = CartService.convert(organization=self.org, cart_id=cart.pk, target='invoice', actor=self.actor,
            membership=membership_for(self.actor, self.org))
        self.assertEqual(list(invoice.items.order_by('id').values_list('base_quantity', flat=True)), [Decimal('305'), Decimal('305')])
        self.pay(invoice)
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, Decimal('2440'))

    def test_old_walk_in_cart_uses_standard_pack_price_and_reviews_saved_wholesale_price(self, ready):
        from django.contrib.auth import get_user_model
        from django.http import QueryDict
        from products.models import Product
        from users.models import UserAccessProfile
        from users.permissions import membership_for
        from .models import Cart
        from .services import CartService

        Product.objects.unscoped().filter(pk=self.product.pk).update(
            allow_wholesale=True, wholesale_min_quantity=305, wholesale_price=Decimal('2'),
        )
        cart = Cart.objects.create(tenant=self.org, organization=self.org, created_by=self.actor,
                                   sale_pricing_category=Cart.SalePricingCategory.LEGACY_RETAIL)
        membership = membership_for(self.actor, self.org)
        piece = StockContainer.objects.order_by('pk').first()
        data = QueryDict(mutable=True)
        data.update(product=str(self.product.pk), quantity='1', discount_amount='0',
                    sale_packaging=str(self.package.pk), sale_configuration=str(self.product.packaging_version),
                    **{f'container_{piece.pk}': '305'})
        line = CartService.save_line(organization=self.org, cart_id=cart.pk, data=data, actor=self.actor, membership=membership)
        self.assertEqual(line.unit_price, Decimal('900'))

        cart.lines.filter(pk=line.pk).update(unit_price=Decimal('700'))
        detail = reverse('inventory:cart_detail', args=[cart.pk])
        update = reverse('inventory:cart_update_prices', args=[cart.pk])
        self.client.force_login(self.actor)
        response = self.client.get(detail)
        self.assertContains(response, 'Current price is TZS 900 per Box.')
        self.assertContains(response, 'Update cart prices')
        self.assertNotContains(response, 'Legacy retail')
        line.refresh_from_db()
        self.assertEqual(line.unit_price, Decimal('700'))

        with self.assertRaisesMessage(InventoryError, CartService.PACK_PRICE_REVIEW_MESSAGE):
            CartService.checkout(organization=self.org, cart_id=cart.pk, actor=self.actor,
                                 membership=membership, payment_method='mobile_money')
        self.assertFalse(BillingDocument.objects.exists())
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, Decimal('3050'))

        outsider = get_user_model().objects.create_user(username='other-price-review')
        UserAccessProfile.objects.create(user=outsider, tenant=self.other, role=UserAccessProfile.Role.TENANT_ADMIN)
        self.client.force_login(outsider)
        self.assertEqual(self.client.post(update).status_code, 404)
        line.refresh_from_db()
        self.assertEqual(line.unit_price, Decimal('700'))

        self.client.force_login(self.actor)
        self.assertRedirects(self.client.post(update), detail)
        line.refresh_from_db()
        self.assertEqual(line.unit_price, Decimal('900'))
        response = self.client.get(detail)
        product = next(item for item in response.context['catalog'] if item.pk == self.product.pk)
        self.assertEqual(product.pos_price, self.product.selling_price)
        self.assertEqual(product.cart_quantity, Decimal('305'))
        self.assertContains(response, 'Standard price')
        self.assertNotContains(response, 'Update cart prices')

        receipt = CartService.checkout(organization=self.org, cart_id=cart.pk, actor=self.actor,
                                       membership=membership, payment_method='mobile_money')
        invoice_line = receipt.invoice.items.get()
        self.assertEqual(invoice_line.unit_price, Decimal('900'))
        self.assertEqual(invoice_line.pricing_mode, 'standard')
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, Decimal('2745'))

    def test_standard_pack_invoice_ignores_a_wholesale_line_hint(self, ready):
        from products.models import Product

        Product.objects.unscoped().filter(pk=self.product.pk).update(
            allow_wholesale=True, wholesale_min_quantity=305, wholesale_price=Decimal('2'),
        )
        invoice = BillingService.create_document(
            organization=self.org, created_by=self.actor, customer_id=self.customer.pk,
            document_type='invoice', sale_pricing_category='standard', status='draft',
            items=[LineItemInput(product_id=self.product.pk, quantity=Decimal('1'), unit_price=Decimal('700'),
                                 pricing_mode='wholesale', product_packaging_id=self.package.pk,
                                 packaging_version=self.product.packaging_version)],
        )
        line = invoice.items.get()
        self.assertEqual(line.unit_price, Decimal('900'))
        self.assertEqual(line.pricing_mode, 'standard')

    def test_pack_minimum_counts_only_that_size_in_cart_and_in_split_invoice_lines(self, ready):
        from products.models import Product, UnitOfMeasure
        from products.packaging import PackagingService
        from .models import Cart
        from .services import CartService

        Product.objects.unscoped().filter(pk=self.product.pk).update(allow_wholesale=True, wholesale_min_quantity=305, wholesale_price=2)
        box = PackagingService.update_prices(organization=self.org, actor=self.actor, product_id=self.product.pk,
                                            packaging_id=self.package.pk, prices={}, wholesale_min_packs=2)
        piece_unit = UnitOfMeasure.objects.create(tenant=self.org, organization=self.org, name='Piece', symbol='pc')
        small = self.configure(unit_id=piece_unit.pk, factor='100', wholesale_min_packs=1,
                               prices={'standard_price': '350', 'wholesale_price': '300'})
        self.product.refresh_from_db()
        for count, expected in ((1, Decimal('900')), (2, Decimal('700'))):
            self.assertEqual(CartService.line_pricing(
                product=self.product, sale_pricing_category='wholesale', packaging=box, quantity=count,
                aggregate_base_quantity=1000,
            )[0], expected)

        def item(package=None, quantity=1):
            return LineItemInput(product_id=self.product.pk, quantity=Decimal(quantity),
                                 product_packaging_id=package.pk if package else None,
                                 packaging_version=self.product.packaging_version)

        def invoice(items):
            return BillingService.create_document(organization=self.org, created_by=self.actor, customer_id=self.customer.pk,
                document_type='invoice', sale_pricing_category='wholesale', status='draft', items=items)

        self.assertEqual(list(invoice([item(box), item(small), item(quantity=305)]).items.order_by('pk').values_list('unit_price', flat=True)),
                         [Decimal('900'), Decimal('300'), Decimal('2')])
        self.assertEqual(list(invoice([item(box), item(box)]).items.order_by('pk').values_list('unit_price', flat=True)),
                         [Decimal('700'), Decimal('700')])

    def test_unstocked_pack_does_not_offer_boxes_and_can_switch_to_loose_quantity(self, ready):
        from products.models import UnitOfMeasure
        from .models import Cart

        unit = UnitOfMeasure.objects.create(tenant=self.org, organization=self.org, name='Piece', symbol='pc')
        small = self.configure(unit_id=unit.pk, factor='100', prices={'standard_price': '350'})
        self.product.refresh_from_db()
        self.client.force_login(self.actor)
        cart = Cart.objects.create(tenant=self.org, organization=self.org, created_by=self.actor)
        url = reverse('inventory:cart_line_create', args=[cart.pk])
        box = StockContainer.objects.order_by('pk').first()
        field = f'container_{box.pk}'
        data = {'product': self.product.pk, 'sale_packaging': small.pk, 'quantity': '1', 'discount_amount': '0',
                'sale_configuration': self.product.packaging_version, field: '100'}
        review = self.client.post(url, {**data, 'review_selling_unit': '1'})
        self.assertContains(review, 'No unopened pc (100 m) is in stock.')
        self.assertNotContains(review, f'name="{field}"')
        invalid = self.client.post(url, data)
        self.assertContains(invalid, 'A selected physical piece is unavailable for this selling unit.')
        self.assertFalse(cart.lines.exists())
        loose = {**data, 'sale_packaging': '', 'quantity': '100'}
        review = self.client.post(url, {**loose, 'review_selling_unit': '1'})
        self.assertContains(review, f'name="{field}"')
        self.assertFalse(cart.lines.exists())
        response = self.client.post(url, loose)
        self.assertEqual(response.status_code, 302, response.context['form'].errors if response.context else '')
        line = cart.lines.get()
        self.assertIsNone(line.packaging_id)
        self.assertEqual(line.base_quantity, Decimal('100'))
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, Decimal('3050'))

    def test_separate_pieces_cannot_supply_whole_package(self, ready):
        self.pay(self.invoice('150'))
        opened = StockContainer.objects.get(state='opened')
        with self.assertRaises(BillingServiceError):
            self.invoice('1', package=True, selections=[(opened.pk, Decimal('305'))])

    def test_equal_net_revenue_after_discount_is_rejected(self, ready):
        from dataclasses import replace
        candidate = self.invoice('1', package=True)
        line = candidate.items.get()
        line.discount_amount = Decimal('595')
        line.line_total = Decimal('305')
        with self.assertRaises(BillingServiceError):
            BillingService._validate_product_cost_floors(organization=self.org, actor=self.actor, line_items=[line])

    def test_stale_configuration_fails_payment_and_preserves_historical_label(self, ready):
        from products.packaging import PackagingService
        invoice = self.invoice('1', package=True)
        PackagingService.update_prices(organization=self.org, actor=self.actor, product_id=self.product.pk,
            packaging_id=self.package.pk, prices={'standard_price': '950'})
        with self.assertRaises((InventoryError, BillingServiceError)):
            self.pay(invoice)
        self.assertEqual(invoice.items.get().unit_snapshot, 'Box')
        self.assertEqual(invoice.items.get().unit_price, Decimal('900'))
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, Decimal('3050'))

    def test_api_commercial_units_and_reviewed_pieces_match_paid_stock(self, ready):
        from rest_framework.test import APIClient
        from rest_framework.authtoken.models import Token
        from integrations.models import IntegrationConsumer
        IntegrationConsumer.objects.create(user=self.actor, organization=self.org, name='Packaging API')
        token = Token.objects.create(user=self.actor)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')
        container = StockContainer.objects.order_by('pk').first()
        payload = {'customer_id': self.customer.pk, 'sale_pricing_category': 'standard', 'status': 'issued',
            'items': [{'product_id': self.product.pk, 'quantity': '1', 'product_packaging_id': self.package.pk,
                'packaging_version': self.product.packaging_version,
                'container_selections': [{'container_id': container.pk, 'base_quantity': '305'}]}]}
        response = client.post('/api/inventory/invoices/', payload, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['items'][0]['unit_snapshot'], 'Box')
        self.assertEqual(Decimal(response.data['items'][0]['base_quantity']), Decimal('305'))
        self.assertEqual(Decimal(response.data['items'][0]['unit_price']), Decimal('900'))
        invoice = BillingDocument.objects.get(pk=response.data['id'])
        paid = client.post(f'/api/inventory/invoices/{invoice.pk}/pay/', {'amount_paid': str(invoice.total),
            'payment_method': 'cash', 'payment_reference': 'PACKAGING-API'}, format='json')
        self.assertEqual(paid.status_code, 201, paid.data)
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, Decimal('2745'))

    def test_piece_review_page_enforces_invoice_access_and_saves_without_stock(self, ready):
        from django.urls import reverse
        invoice = self.invoice('1', package=True)
        self.client.force_login(self.actor)
        url = reverse('inventory:invoice_containers', args=[invoice.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Selections reserve no stock')
        container = StockContainer.objects.order_by('pk').last()
        line = invoice.items.get()
        response = self.client.post(url, {f'line_{line.pk}_container_{container.pk}': '305'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(line.container_selections.get().container_id, container.pk)
        self.assertEqual(InventoryBalance.objects.get(product=self.product).quantity, Decimal('3050'))

    def test_quotation_conversion_and_historical_receipt_keep_commercial_snapshot(self, ready):
        from products.packaging import PackagingService
        invoice = self.invoice('1', package=True)
        source = invoice.items.get()
        quotation = BillingService.create_document(organization=self.org, created_by=self.actor,
            document_type='quotation', customer_id=self.customer.pk, status='draft', sale_pricing_category='standard',
            items=[LineItemInput(product_id=self.product.pk, quantity=Decimal('1'), product_packaging_id=self.package.pk,
                packaging_version=self.product.packaging_version,
                container_selections=tuple(source.container_selections.values_list('container_id', 'base_quantity')))])
        converted = BillingService.create_invoice_from_quotation(organization=self.org, created_by=self.actor, quotation_id=quotation.pk)
        line = converted.items.get()
        self.assertEqual(line.unit_snapshot, 'Box')
        self.assertEqual(line.base_quantity, Decimal('305'))
        self.assertEqual(line.container_selections.count(), 1)
        from .packaging_sales import PackagingSelectionService
        from users.permissions import membership_for
        PackagingSelectionService.review_document(organization=self.org, actor=self.actor, document_id=converted.pk,
            membership=membership_for(self.actor, self.org), selections={line.pk: list(line.container_selections.values_list('container_id', 'base_quantity'))}, issue=True)
        receipt = self.pay(converted)
        PackagingService.update_prices(organization=self.org, actor=self.actor, product_id=self.product.pk,
            packaging_id=self.package.pk, prices={'standard_price': '950'})
        self.assertEqual(converted.items.get().unit_price, Decimal('900'))
        self.assertEqual(converted.items.get().unit_snapshot, 'Box')
        self.assertEqual(self.pay(converted).pk, receipt.pk)


from concurrent.futures import ThreadPoolExecutor
from django.db import connections, close_old_connections
from django.test import TransactionTestCase


@patch('products.packaging.workflows_ready', return_value=True)
class PackagingSaleConcurrencyTests(ReceiptFixture, TransactionTestCase):
    def test_box_and_piece_payment_compete_for_last_sealed_container(self, ready):
        self.line(quantity='1'); self.receive()
        container = StockContainer.objects.get()
        invoices = []
        for quantity, package in [('1', True), ('1', False)]:
            invoices.append(BillingService.create_document(organization=self.org, created_by=self.actor,
                document_type='invoice', customer_id=self.customer.pk, status='issued', tax_rate=Decimal('0'),
                sale_pricing_category='standard', items=[LineItemInput(product_id=self.product.pk,
                    quantity=Decimal(quantity), product_packaging_id=self.package.pk if package else None,
                    packaging_version=self.product.packaging_version,
                    container_selections=((container.pk, Decimal('305') if package else Decimal('1')),))]))
        def pay(invoice):
            close_old_connections()
            try:
                BillingService.create_receipt_from_invoice(organization=self.org, created_by=self.actor,
                    invoice_id=invoice.pk, amount_paid=invoice.total, payment_method='cash', payment_reference=f'RACE-{invoice.pk}')
                return True
            except (InventoryError, BillingServiceError):
                return False
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            result = list(pool.map(pay, invoices))
        self.assertEqual(sum(result), 1)
        self.assertEqual(BillingDocument.objects.filter(document_type='receipt').count(), 1)
        self.assertEqual(ContainerAllocation.objects.count(), 1)
        self.assertIn(InventoryBalance.objects.get(product=self.product).quantity, [Decimal('0'), Decimal('304')])
        container.refresh_from_db()
        self.assertEqual(container.remaining_quantity, InventoryBalance.objects.get(product=self.product).quantity)
