"""Bounded, atomic new-product batches. No inventory mutation occurs here."""
import json
import hashlib
from uuid import uuid4

from django import forms
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.contrib import messages
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse

from audit.models import AuditLog
from custom_fields.services import CustomFieldService
from custom_fields.mixins import CustomFieldPageContextMixin
from inventory.services import audit
from internetservices.tailwind import apply_tailwind
from users.models import Organization
from users.permissions import PermissionCode, has_tenant_permission, require_permission
from users.tenancy import require_organization
from .creation import save_purchase_product
from .forms import ProductForm
from .models import Product, ProductCategory, UnitOfMeasure
from . import packaging
from .pricing import can_view_cost

MAX_ROWS = 200
MAX_IMAGES = 24 * 1024 * 1024
MAX_IMAGE_COUNT = 50
GRID = [('name', 'Name / brand'), ('model_number', 'Model'), ('sku', 'Product code (SKU)'),
        ('catalog_category', 'Category'), ('sales_unit', 'Sales unit'),
        ('buying_price', 'Buying price (TZS)'), ('selling_price', 'Standard price (TZS)'),
        ('technician_price', 'Technician price (TZS)'), ('description', 'Description'), ('image', 'Picture')]


class BatchRowError(Exception):
    def __init__(self, row_id, errors):
        self.row_id = row_id
        self.errors = errors
        super().__init__('A product row could not be saved.')


def submission_fingerprint(rows, files):
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(',', ':')).encode())
    for key, upload in sorted(files.items()):
        digest.update(key.encode())
        for chunk in upload.chunks():
            digest.update(chunk)
        upload.seek(0)
    return digest.hexdigest()


def meaningful_row(values, baseline):
    """Compare typed defaults: compact decimal widgets render 0.00 as 0."""
    for name, field in baseline.fields.items():
        if name == 'image' or name not in values:
            continue
        try:
            if field.to_python(values[name]) != field.to_python(baseline[name].value()):
                return True
        except ValidationError:
            return True
    return False


class CatalogRowForm(ProductForm):
    sell_in_two_units = forms.BooleanField(required=False, label='Sell in two units')
    second_unit = forms.ModelChoiceField(UnitOfMeasure.objects.none(), required=False, label='Second selling unit')
    units_per_second_unit = forms.IntegerField(
        min_value=1, max_value=9999999999, required=False, label='Base units in one second unit',
    )
    second_unit_price = forms.DecimalField(
        max_digits=12, decimal_places=2, min_value=0, required=False, label='Price per second unit (TZS)',
    )
    second_unit_fields = ('second_unit', 'units_per_second_unit', 'second_unit_price')

    def __init__(self, *args, can_configure_second_unit=None, **kwargs):
        super().__init__(*args, **kwargs)
        if can_configure_second_unit is None:
            try:
                packaging.authorize(organization=self.organization, actor=self.actor, stock=True)
            except PermissionDenied:
                can_configure_second_unit = False
            else:
                can_configure_second_unit = True
        self.can_configure_second_unit = can_configure_second_unit
        if not can_configure_second_unit:
            self.fields['sell_in_two_units'].widget = forms.HiddenInput()
            for name in self.second_unit_fields:
                self.fields.pop(name)
        else:
            self.fields['second_unit'].queryset = UnitOfMeasure.objects.filter(
                tenant=self.organization, is_active=True,
            ).order_by('name')
            apply_tailwind(self)
        if self.is_bound and not self.fields['sell_in_two_units'].to_python(self['sell_in_two_units'].value()):
            for name in self.second_unit_fields:
                if name in self.fields:
                    self.fields[name].disabled = True

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get('sell_in_two_units'):
            return cleaned
        if not self.can_configure_second_unit:
            self.add_error(None, 'You do not have permission to configure a second selling unit.')
            return cleaned
        if (cleaned['item_type'] != Product.ItemType.PHYSICAL or not cleaned.get('track_stock')
                or cleaned.get('is_serialized')):
            self.add_error('sell_in_two_units', 'Choose a stock-tracked product without serial numbers.')
        for name in self.second_unit_fields:
            if cleaned.get(name) is None and name not in self.errors:
                self.add_error(name, 'Enter a value for the second selling unit.')
        base_unit = cleaned.get('sales_unit')
        if base_unit is None:
            self.add_error('sell_in_two_units', 'Choose a base sales unit first.')
        elif cleaned.get('second_unit') == base_unit:
            self.add_error('second_unit', 'Choose a unit different from the base sales unit.')
        if all(cleaned.get(name) is not None for name in ('buying_price', 'units_per_second_unit', 'second_unit_price')):
            if cleaned['second_unit_price'] <= cleaned['buying_price'] * cleaned['units_per_second_unit']:
                self.add_error('second_unit_price', 'The second unit price must be greater than its buying cost.')
        return cleaned


def configure_new_product_units(*, product, form, organization, actor):
    from inventory.packaging import PackagingActivationService

    values = form.cleaned_data
    packaging.PackagingService.configure(
        organization=organization, actor=actor, product_id=product.pk,
        unit_id=values['second_unit'].pk, factor=values['units_per_second_unit'],
        prices={'standard_price': values['second_unit_price']},
    )
    product.refresh_from_db(fields=['packaging_version'])
    PackagingActivationService.change(
        organization=organization, actor=actor, product_id=product.pk, enabled=True,
        request_key=uuid4(), reason='Second selling unit selected at product creation.',
        expected_quantity=0, expected_average_cost=product.buying_price,
        expected_version=product.packaging_version, containers=[],
    )


def workspace_form(organization, actor, *args, purchase_modal=False, **kwargs):
    form = CatalogRowForm(*args, organization=organization, actor=actor, **kwargs)
    form.fields['category'].disabled = True
    if purchase_modal:
        for name, value in (
            ('item_type', Product.ItemType.PHYSICAL), ('track_stock', True), ('is_active', True),
        ):
            form.initial[name] = value
            form.fields[name].disabled = True
    if not can_view_cost(actor=actor, organization=organization):
        form.fields['buying_price'].disabled = True
        form.fields['buying_price'].initial = 0
    return form


@transaction.atomic
def product_workspace(request, *, purchase_modal=False):
    organization = require_organization(request)
    require_permission(request, PermissionCode.PRODUCTS_CREATE)
    if request.method == 'GET':
        form = workspace_form(organization, request.user, purchase_modal=purchase_modal)
        limit = MAX_ROWS
        if purchase_modal:
            try:
                limit = min(max(int(request.GET.get('remaining', MAX_ROWS)), 1), MAX_ROWS)
            except ValueError:
                return JsonResponse({'message': 'Invalid purchase row limit.'}, status=400)
        columns = [(name, label) for name, label in GRID
                   if name != 'buying_price' or can_view_cost(actor=request.user, organization=organization)]
        for name, field in form.fields.items():
            field.widget.attrs['data-field'] = name
            # Native selects keep each cell's keyboard/label contract intact.
            field.widget.attrs.pop('data-searchable-select', None)
        rules = {str(c.pk): {'allowed': [unit.pk for unit in c.allowed_units.all()],
                            'default': c.default_unit_id}
                 for c in ProductCategory.objects.filter(tenant=organization, is_active=True).prefetch_related('allowed_units')}
        modal_context = CustomFieldPageContextMixin()
        modal_context.request = request
        context = modal_context.get_custom_field_modal_context(target_model='product')
        detail_names = ('tax_eligible', 'is_serialized', 'track_expiry', 'reorder_threshold')
        if not purchase_modal:
            detail_names = ('item_type', 'is_active', 'track_stock', *detail_names)
        context.update({
            'embedded_create': purchase_modal,
            'row_limit': limit,
            'quick_category_units': form.fields['sales_unit'].queryset,
            'can_manage_custom_fields': has_tenant_permission(request.user, organization, PermissionCode.CUSTOM_FIELD_MANAGE),
            'custom_field_inline_use': True,
            'custom_field_grid': True,
            'columns': [{'name': n, 'label': label, 'field': form[n]} for n, label in columns],
            'detail_fields': [form[n] for n in detail_names],
            'second_unit_toggle': form['sell_in_two_units'] if form.can_configure_second_unit else None,
            'second_unit_fields': [form[name] for name in form.second_unit_fields if name in form.fields],
            'wholesale_fields': [form[n] for n in ('allow_wholesale', 'wholesale_price', 'wholesale_min_quantity')],
            'additional_fields': [form[n] for n in form.custom_field_names],
            'required_details': form.has_required_custom_fields,
            'unit_rules': rules,
            'batch_token': signing.dumps({
                'tenant': organization.pk, 'actor': request.user.pk, 'key': str(uuid4()),
                'purchase_modal': purchase_modal, 'limit': limit,
            }, salt='product-batch'),
        })
        return render(request, 'products/product_workspace.html', context)
    try:
        token = signing.loads(request.POST.get('batch_token', ''), salt='product-batch', max_age=86400)
        if (token['tenant'] != organization.pk or token['actor'] != request.user.pk
                or token.get('purchase_modal', False) != purchase_modal):
            raise ValueError('Invalid submission token.')
        # Serialize replay checks and validation together. Otherwise an identical
        # manual-SKU retry can see the first commit during form validation and
        # incorrectly report a duplicate before reaching the receipt check.
        Organization.objects.select_for_update().get(pk=organization.pk)
        rows = json.loads(request.POST.get('rows', 'null'))
        limit = token.get('limit', MAX_ROWS)
        if not isinstance(rows, list) or not 1 <= len(rows) <= limit:
            raise ValueError(f'Enter between 1 and {limit} rows.')
        if len(request.FILES) > MAX_IMAGE_COUNT or sum(f.size for f in request.FILES.values()) > MAX_IMAGES:
            raise ValueError('Use at most 50 pictures, totaling 24 MB or smaller.')
        fingerprint = submission_fingerprint(rows, request.FILES)
        prior = AuditLog.objects.unscoped().filter(tenant=organization, actor=request.user,
                action='inventory.products.batch_created', metadata__batch_key=token['key']).first()
        if prior:
            if prior.metadata.get('fingerprint') != fingerprint:
                return JsonResponse({'message': 'Submission key was already used with different content.'}, status=409)
            if purchase_modal:
                return purchase_products_response(request, prior.metadata['product_ids'], replayed=True)
            return JsonResponse({'redirect': reverse('product-list'), 'replayed': True})
        ids = [r['id'] for r in rows]
        if any(not isinstance(i, str) or not i.isalnum() or len(i) > 64 for i in ids) or len(set(ids)) != len(ids):
            raise ValueError('Invalid row identifiers.')
        forms_to_save, errors, explicit_skus = [], {}, set()
        baseline = workspace_form(organization, request.user, purchase_modal=purchase_modal)
        for row in rows:
            values = row['values']
            if not isinstance(values, dict) or any(isinstance(v, (dict, list)) for v in values.values()):
                raise ValueError('Invalid cell values.')
            form = workspace_form(organization, request.user, values,
                                  {'image': request.FILES[row['id']]} if row['id'] in request.FILES else {},
                                  purchase_modal=purchase_modal,
                                  can_configure_second_unit=baseline.can_configure_second_unit)
            meaningful = meaningful_row(values, baseline) or row['id'] in request.FILES
            if not meaningful:
                continue
            valid = form.is_valid()
            sku = str(values.get('sku', '')).strip().upper()
            if sku and sku in explicit_skus:
                form.add_error('sku', 'Duplicate SKU in this batch.')
                valid = False
            explicit_skus.add(sku)
            if not valid:
                errors[row['id']] = form.errors.get_json_data()
            forms_to_save.append((row, form))
        if errors:
            return JsonResponse({'errors': errors}, status=400)
        if not forms_to_save:
            raise ValueError('Enter at least one product.')
        product_ids = save_product_batch(organization=organization, actor=request.user, forms_to_save=forms_to_save, batch_key=token['key'], fingerprint=fingerprint)
        if purchase_modal:
            return purchase_products_response(request, product_ids, replayed=False)
        created = bool(product_ids)
        if created:
            messages.success(request, f'{len(forms_to_save)} products created. Stock remains unchanged.')
        return JsonResponse({'redirect': reverse('product-list'), 'count': len(forms_to_save), 'replayed': not created})
    except BatchRowError as exc:
        return JsonResponse({'errors': {exc.row_id: exc.errors}}, status=400)
    except (ValueError, KeyError, TypeError, signing.BadSignature, ValidationError) as exc:
        return JsonResponse({'message': '; '.join(exc.messages) if isinstance(exc, ValidationError) else str(exc)}, status=400)


def purchase_products_response(request, product_ids, *, replayed):
    from inventory.purchase_products import packaging_prefetch, purchase_product_result

    organization = require_organization(request)
    products = {
        product.pk: product
        for product in Product.objects.filter(
            tenant=organization, pk__in=product_ids, is_active=True, track_stock=True,
            item_type=Product.ItemType.PHYSICAL,
        ).select_related('sales_unit').prefetch_related(packaging_prefetch(organization))
    }
    include_cost = has_tenant_permission(
        request.user, organization, PermissionCode.COST_REPORT_VIEW, membership=request.membership,
    )
    return JsonResponse({
        'products': [purchase_product_result(products[pk], include_cost=include_cost)
                     for pk in product_ids if pk in products],
        'unavailable_count': len(product_ids) - len(products),
        'replayed': replayed,
    })


def save_product_batch(*, organization, actor, forms_to_save, batch_key, fingerprint=None):
    """Persist validated product forms, audit and custom fields as one aggregate."""
    if not has_tenant_permission(actor, organization, PermissionCode.PRODUCTS_CREATE):
        raise PermissionDenied("Insufficient permissions.")
    if not 1 <= len(forms_to_save) <= MAX_ROWS:
        raise ValidationError('Enter between 1 and 200 products.')
    if any(form.organization != organization or form.actor != actor for _, form in forms_to_save):
        raise PermissionDenied('Batch forms must belong to the active business and actor.')
    stored = []
    product_ids = {}
    try:
        with transaction.atomic():
            # A tenant row lock serializes both SKU allocation and token consumption.
            Organization.objects.select_for_update().get(pk=organization.pk)
            prior = AuditLog.objects.unscoped().filter(tenant=organization, actor=actor,
                action='inventory.products.batch_created', metadata__batch_key=batch_key).first()
            if prior:
                if prior.metadata.get('fingerprint') != fingerprint:
                    raise ValidationError('Submission key was already used with different content.')
                return prior.metadata.get('product_ids', [])
            # Explicit SKUs reserve their names before automatic allocation.
            for row, form in sorted(forms_to_save, key=lambda pair: not bool(str(pair[0]['values'].get('sku', '')).strip())):
                product = form.save(commit=False)
                product.quantity = product.stock = 0
                try:
                    save_purchase_product(product, organization=organization, supplied_sku=str(row['values'].get('sku', '')), max_attempts=1000)
                except ValidationError as exc:
                    form.add_error(None, exc)
                    raise BatchRowError(row['id'], form.errors.get_json_data()) from exc
                finally:
                    if product.image and product.image._committed:
                        stored.append((product.image.storage, product.image.name))
                if form.cleaned_data.get('sell_in_two_units'):
                    try:
                        configure_new_product_units(product=product, form=form, organization=organization, actor=actor)
                    except ValidationError as exc:
                        form.add_error('sell_in_two_units', exc)
                        raise BatchRowError(row['id'], form.errors.get_json_data()) from exc
                CustomFieldService.save_custom_field_values(product, form.cleaned_data, user=actor)
                audit(organization=organization, actor=actor, action='inventory.product.created', obj=product,
                      new_value={'sku': product.sku, 'name': product.name, 'item_type': product.item_type, 'has_image': bool(product.image)})
                product_ids[row['id']] = product.pk
            ordered_ids = [product_ids[row['id']] for row, _ in forms_to_save]
            audit(organization=organization, actor=actor, action='inventory.products.batch_created', obj=organization,
                  metadata={'batch_key': batch_key, 'count': len(ordered_ids), 'fingerprint': fingerprint,
                            'product_ids': ordered_ids})
    except Exception:
        for storage, name in stored:
            storage.delete(name)
        raise
    return ordered_ids
