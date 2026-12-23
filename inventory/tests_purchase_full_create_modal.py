import json

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from products.models import Product, ProductCategory, UnitOfMeasure
from users.models import Organization, TenantMembership, TenantPermissionGrant, UserAccessProfile
from users.permissions import PermissionCode

from .models import Purchase, StockMovement, Supplier


class PurchaseFullCreateModalTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(name='Modal Tenant', slug='modal-tenant')
        self.user = get_user_model().objects.create_user(username='modal-admin', password='pass')
        UserAccessProfile.objects.create(
            user=self.user, tenant=self.organization, role=UserAccessProfile.Role.TENANT_ADMIN,
        )
        self.unit = UnitOfMeasure.objects.create(
            organization=self.organization, tenant=self.organization, name='Piece', symbol='pc',
        )
        self.category = ProductCategory.objects.create(
            organization=self.organization, tenant=self.organization, name='Routers', default_unit=self.unit,
        )
        self.category.allowed_units.add(self.unit)
        self.client.force_login(self.user)
        self.catalog_url = reverse('product-create')
        self.workspace_url = self.catalog_url + '?purchase_modal=workspace'

    def workspace_row(self, row_id='r1', **fields):
        return {'id': row_id, 'values': {
            'name': 'New router', 'catalog_category': str(self.category.pk),
            'sales_unit': str(self.unit.pk), 'buying_price': '100.50', 'selling_price': '200',
            'wholesale_min_quantity': '1',
            **fields,
        }}

    def test_workspace_links_to_full_create_forms(self):
        response = self.client.get(reverse('inventory:purchase_create'))
        self.assertContains(response, 'data-create-record-dialog')
        self.assertContains(response, 'data-create-record-kind="supplier"')
        self.assertContains(response, 'data-create-record-kind="product"')
        self.assertContains(response, f'{self.catalog_url}?purchase_modal=workspace')

    def test_product_dialog_reuses_catalog_grid_and_preserves_purchase_row_capacity(self):
        catalog = self.client.get(self.catalog_url)
        url = self.workspace_url + '&remaining=1'
        modal = self.client.get(url)
        self.assertEqual(modal['X-Frame-Options'], 'SAMEORIGIN')
        self.assertTemplateUsed(modal, 'products/product_workspace.html')
        self.assertEqual(
            [column['name'] for column in catalog.context['columns']],
            [column['name'] for column in modal.context['columns']],
        )
        self.assertContains(modal, 'data-row-limit="1"')
        self.assertContains(modal, 'data-second-unit-fields')
        self.assertNotContains(modal, 'data-field="item_type"')
        response = self.client.post(url, {
            'batch_token': modal.context['batch_token'],
            'rows': json.dumps([self.workspace_row(), self.workspace_row('r2')]),
        })
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Product.objects.filter(tenant=self.organization).exists())

    def test_workspace_batch_returns_purchase_metadata_and_replays_in_entry_order(self):
        token = self.client.get(self.workspace_url).context['batch_token']
        payload = {'batch_token': token, 'rows': json.dumps([
            self.workspace_row(
                item_type=Product.ItemType.SERVICE, track_stock=False, is_active=False,
                is_serialized=True, track_expiry=True, technician_price='175',
                allow_wholesale=True, wholesale_price='170', wholesale_min_quantity=5, quantity=500,
            ),
            self.workspace_row('r2', name='Second router', sku='MANUAL-001'),
        ])}
        response = self.client.post(self.workspace_url, payload)
        self.assertEqual(response.status_code, 200, response.content)
        products = response.json()['products']
        self.assertEqual([item['name'] for item in products], ['New router', 'Second router'])
        self.assertEqual(products[0]['buying_price'], '100.500000')
        self.assertEqual(products[0]['selling_price'], '200.00')
        self.assertTrue(products[0]['serialized'])
        self.assertTrue(products[0]['expiry'])
        product = Product.objects.get(tenant=self.organization, pk=products[0]['id'])
        self.assertEqual(product.item_type, Product.ItemType.PHYSICAL)
        self.assertTrue(product.track_stock)
        self.assertTrue(product.is_active)
        self.assertEqual(product.wholesale_min_quantity, 5)
        self.assertEqual(product.technician_price, 175)
        self.assertEqual(product.quantity, 0)
        replay = self.client.post(self.workspace_url, payload).json()
        self.assertTrue(replay['replayed'])
        self.assertEqual(replay['products'], products)
        self.assertEqual(Product.objects.filter(tenant=self.organization).count(), 2)
        self.assertFalse(Purchase.objects.filter(tenant=self.organization).exists())
        self.assertFalse(StockMovement.objects.filter(tenant=self.organization).exists())

    def test_workspace_batch_rejects_foreign_choices_and_tokens_from_catalog(self):
        other = Organization.objects.create(name='Other tenant', slug='other-modal-tenant')
        foreign = UnitOfMeasure.objects.create(tenant=other, organization=other, name='Foreign')
        modal_token = self.client.get(self.workspace_url).context['batch_token']
        catalog_token = self.client.get(self.catalog_url).context['batch_token']
        rows = json.dumps([self.workspace_row(), self.workspace_row('r2', sales_unit=str(foreign.pk))])
        invalid = self.client.post(self.workspace_url, {'batch_token': modal_token, 'rows': rows})
        self.assertEqual(invalid.status_code, 400)
        self.assertIn('sales_unit', invalid.json()['errors']['r2'])
        valid_rows = json.dumps([self.workspace_row()])
        self.assertEqual(self.client.post(
            self.workspace_url, {'batch_token': catalog_token, 'rows': valid_rows},
        ).status_code, 400)
        self.assertEqual(self.client.post(
            self.catalog_url, {'batch_token': modal_token, 'rows': valid_rows},
        ).status_code, 400)
        self.assertFalse(Product.objects.filter(tenant=self.organization).exists())

    def test_workspace_batch_requires_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        token = client.get(self.workspace_url).context['batch_token']
        response = client.post(self.workspace_url, {
            'batch_token': token, 'rows': json.dumps([self.workspace_row()]),
        })
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Product.objects.filter(tenant=self.organization).exists())

    def test_workspace_returns_second_selling_unit_for_an_explicitly_enabled_product(self):
        pack = UnitOfMeasure.objects.create(
            tenant=self.organization, organization=self.organization, name='Pack', symbol='pk',
        )
        token = self.client.get(self.workspace_url).context['batch_token']
        response = self.client.post(self.workspace_url, {'batch_token': token, 'rows': json.dumps([
            self.workspace_row(
                sell_in_two_units=True, second_unit=str(pack.pk), units_per_second_unit=10,
                second_unit_price='1500',
            ),
        ])})
        self.assertEqual(response.status_code, 200, response.content)
        product, = response.json()['products']
        self.assertTrue(product['packaging_enabled'])
        option, = product['packaging_options']
        self.assertEqual(option['label'], f'{pack.label} (10 {self.unit.label})')
        self.assertFalse(StockMovement.objects.filter(tenant=self.organization).exists())

    def test_delegated_buyer_without_product_create_cannot_open_or_submit_dialog(self):
        buyer = get_user_model().objects.create_user(username='modal-buyer')
        membership = TenantMembership.objects.create(
            tenant=self.organization, user=buyer, base_role=TenantMembership.BaseRole.SALES,
        )
        TenantPermissionGrant.objects.create(
            membership=membership, action_code=PermissionCode.PURCHASES_CREATE,
            granted_by=TenantMembership.objects.get(tenant=self.organization, user=self.user),
        )
        self.client.force_login(buyer)
        response = self.client.get(reverse('inventory:purchase_create'))
        self.assertNotContains(response, 'data-open-quick-product')
        self.assertEqual(self.client.get(self.workspace_url).status_code, 403)
        self.assertEqual(self.client.post(self.workspace_url, {'rows': '[]'}).status_code, 403)

    def test_supplier_modal_renders_and_saves_advanced_fields(self):
        url = reverse('inventory:supplier_create') + '?purchase_modal=1'
        response = self.client.get(url)
        self.assertEqual(response['X-Frame-Options'], 'SAMEORIGIN')
        for field in ('company_name', 'contact_person', 'phone', 'email', 'physical_address', 'tin_vrn', 'notes', 'is_active'):
            self.assertContains(response, f'name="{field}"')
        response = self.client.post(url, {
            'company_name': 'Complete Supplier', 'phone': '+255700000000',
            'contact_person': 'Amina', 'email': 'amina@example.com',
            'physical_address': 'Arusha', 'tin_vrn': 'TIN-123', 'notes': 'Deliver Fridays',
            'is_active': '',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['X-Frame-Options'], 'SAMEORIGIN')
        self.assertContains(response, 'purchase-modal-created')
        supplier = Supplier.objects.get(tenant=self.organization)
        self.assertEqual(supplier.contact_person, 'Amina')
        self.assertEqual(supplier.physical_address, 'Arusha')
        self.assertTrue(supplier.is_active)

    def test_product_modal_preserves_full_form_and_purchase_eligibility(self):
        url = reverse('product-create') + '?purchase_modal=1'
        response = self.client.get(url)
        self.assertEqual(response['X-Frame-Options'], 'SAMEORIGIN')
        for field in ('name', 'sku', 'image', 'brand', 'model_number', 'buying_price', 'selling_price',
                      'technician_price', 'wholesale_price', 'reorder_threshold', 'description'):
            self.assertContains(response, f'name="{field}"')
        response = self.client.post(url, {
            'name': 'Complete Router', 'sku': 'ROUTER-001',
            'catalog_category': self.category.pk, 'sales_unit': self.unit.pk,
            'item_type': Product.ItemType.SERVICE, 'track_stock': '', 'is_active': '',
            'buying_price': '100.00', 'selling_price': '150.00',
            'technician_price': '140.00', 'brand': 'MikroTik', 'model_number': 'RB-1',
            'description': 'Purchase ready', 'reorder_threshold': '2',
            'wholesale_min_quantity': '1', 'category': 'hardware', 'quantity': '500',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['X-Frame-Options'], 'SAMEORIGIN')
        self.assertContains(response, 'purchase-modal-created')
        self.assertEqual(response.context['created_record']['buying_price'], '100.00')
        product = Product.objects.get(tenant=self.organization)
        self.assertEqual(product.brand, 'MikroTik')
        self.assertEqual(product.model_number, 'RB-1')
        self.assertEqual(product.buying_price, 100)
        self.assertEqual(product.item_type, Product.ItemType.PHYSICAL)
        self.assertTrue(product.track_stock)
        self.assertTrue(product.is_active)
        self.assertEqual(product.quantity, 0)

    def test_modal_creation_requires_owning_permissions(self):
        staff = get_user_model().objects.create_user(username='modal-staff', password='pass')
        UserAccessProfile.objects.create(
            user=staff, tenant=self.organization, role=UserAccessProfile.Role.TENANT_STAFF,
        )
        self.client.force_login(staff)
        self.assertEqual(
            self.client.get(reverse('inventory:supplier_create') + '?purchase_modal=1').status_code, 403,
        )
        self.assertEqual(
            self.client.get(reverse('product-create') + '?purchase_modal=1').status_code, 403,
        )
        self.assertEqual(self.client.get(self.workspace_url).status_code, 403)
        self.assertEqual(self.client.post(self.workspace_url, {'rows': '[]'}).status_code, 403)
