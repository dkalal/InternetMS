from urllib.parse import urlsplit
from uuid import uuid4

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import Resolver404, resolve, reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from internetservices.tailwind import apply_tailwind
from products.models import Product
from products.packaging import authorize as authorize_stock_configuration
from users.tenancy import require_organization

from .box_opening import authorize_opening, configure_box_opening, latest_opening_id, open_box, validate_box_opening_product
from .models import BoxOpeningRule
from .services import InventoryError


class MeterSkuSelect(forms.Select):
    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex=subindex, attrs=attrs)
        if str(value) in self.disabled_values:
            option['attrs']['disabled'] = True
        return option


class BoxOpeningRuleForm(forms.Form):
    meter_sku = forms.CharField(label='Meter SKU', max_length=100, widget=MeterSkuSelect,
                               help_text='Search by product name or SKU. Unavailable products show why they cannot be selected.')
    meters_per_box = forms.IntegerField(label='Meters per sealed box', min_value=1, max_value=2147483647)

    def __init__(self, *args, choices, search_url, **kwargs):
        super().__init__(*args, **kwargs)
        widget = self.fields['meter_sku'].widget
        widget.choices = [('', 'Choose a meter SKU'), *((sku, row['text']) for sku, row in choices.items())]
        widget.disabled_values = {sku for sku, row in choices.items() if row['disabled']}
        widget.attrs.update({'data-searchable-select': 'true', 'data-search-label': 'Meter SKU',
                             'data-search-placeholder': 'Search products by name or SKU', 'data-search-url': search_url})
        apply_tailwind(self)


METER_PAGE_SIZE = 25


def _meter_option(organization, box, product):
    text = f'{product.name} · {product.sku}'
    if product.sales_unit_id and product.sales_unit.tenant_id == organization.pk:
        text += f' · {product.sales_unit.label}'
    balance = getattr(product, 'inventory_balance', None)
    if product.pk == box.pk:
        reason = 'This is the box SKU'
    elif not product.is_active:
        reason = 'Inactive product'
    else:
        try:
            validate_box_opening_product(organization, product)
        except InventoryError as exc:
            reason = str(exc)
        else:
            if product.sales_unit_id == box.sales_unit_id:
                reason = 'Same stock unit as the box'
            elif hasattr(product, 'box_opening_source') or hasattr(product, 'box_opening_target'):
                reason = 'Already linked to a box-opening rule'
            elif balance and (balance.tenant_id != organization.pk or balance.organization_id != organization.pk):
                reason = 'Stock records need review'
            elif product.quantity or product.stock or (balance and balance.quantity):
                reason = 'Stock must be zero'
            else:
                reason = ''
    if reason:
        text += f' — {reason.rstrip(".")}'
    return {'value': product.sku, 'text': text, 'disabled': bool(reason)}


@login_required
@require_http_methods(['GET', 'POST'])
@never_cache
def configure(request, pk):
    organization = require_organization(request)
    support = getattr(request, 'support_access', None)
    authorize_stock_configuration(organization=organization, actor=request.user, stock=True, support_session=support)
    products = Product.objects.filter(tenant=organization, organization=organization)
    box = get_object_or_404(products, pk=pk)
    candidates = products.exclude(sku='').select_related(
        'sales_unit', 'inventory_balance', 'box_opening_source', 'box_opening_target',
    ).order_by('name', 'sku', 'pk')
    if request.method == 'GET' and request.GET.get('meter_options') == '1':
        query = request.GET.get('q', '').strip()[:100]
        if query:
            candidates = candidates.filter(Q(name__icontains=query) | Q(sku__icontains=query))
        try:
            page = min(1000, max(1, int(request.GET.get('page', '1'))))
        except ValueError:
            page = 1
        start = (page - 1) * METER_PAGE_SIZE
        rows = list(candidates[start:start + METER_PAGE_SIZE + 1])
        return JsonResponse({'results': [_meter_option(organization, box, product) for product in rows[:METER_PAGE_SIZE]],
                             'more': page < 1000 and len(rows) > METER_PAGE_SIZE})
    rule = BoxOpeningRule.objects.filter(
        tenant=organization, organization=organization, box_product=box,
        meter_product__tenant=organization, meter_product__organization=organization,
    ).select_related('meter_product').first()
    choices = ({product.sku: _meter_option(organization, box, product) for product in candidates[:METER_PAGE_SIZE]}
               if rule is None else {})
    form = BoxOpeningRuleForm(request.POST if request.method == 'POST' else None, choices=choices,
                             search_url=f"{reverse('inventory:box_opening_configure', args=[pk])}?meter_options=1")
    if request.method == 'POST' and form.is_valid():
        meter = products.filter(sku=form.cleaned_data['meter_sku'].upper()).first()
        if meter is None:
            form.add_error('meter_sku', 'Enter an existing SKU from this business.')
        else:
            try:
                configure_box_opening(
                    organization=organization, actor=request.user, support_session=support,
                    box_id=box.pk, meter_id=meter.pk, meters_per_box=form.cleaned_data['meters_per_box'],
                )
            except InventoryError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, 'Box and meter SKUs are linked.')
                return redirect('product-detail', pk=pk)
    if form.is_bound:
        sku = form['meter_sku'].value()
        if sku and sku not in choices:
            selected = candidates.filter(sku=sku.upper()).first()
            if selected:
                option = _meter_option(organization, box, selected)
                widget = form.fields['meter_sku'].widget
                widget.choices.append((sku, option['text']))
                if option['disabled']:
                    widget.disabled_values.add(sku)
    return render(request, 'inventory/box_opening_rule.html', {'box': box, 'rule': rule, 'form': form})


def _return_to(request, fallback):
    candidate = request.POST.get('next') if request.method == 'POST' else request.GET.get('next')
    if candidate and candidate.startswith('/') and url_has_allowed_host_and_scheme(candidate, allowed_hosts=set()):
        try:
            match = resolve(urlsplit(candidate).path)
        except (Resolver404, ValueError):
            pass
        else:
            if match.view_name in {'inventory:cart_detail', 'inventory:cart_workspace', 'inventory:stock_list'}:
                return candidate
    return fallback


@login_required
@require_http_methods(['GET', 'POST'])
def confirm(request, pk):
    organization = require_organization(request)
    support = getattr(request, 'support_access', None)
    authorize_opening(organization=organization, actor=request.user, support_session=support)
    rules = BoxOpeningRule.objects.select_related(
        'box_product__inventory_balance', 'meter_product__inventory_balance',
    ).filter(
        tenant=organization, organization=organization,
        box_product__tenant=organization, box_product__organization=organization,
        meter_product__tenant=organization, meter_product__organization=organization,
    )
    rule = get_object_or_404(rules, pk=pk)
    return_to = _return_to(request, reverse('product-detail', args=(rule.box_product_id,)))
    identity = [organization.pk, request.user.pk, rule.pk]
    error = None
    required_length = (request.POST if request.method == 'POST' else request.GET).get('requested_meters', '').strip()
    if request.method == 'POST':
        try:
            token = signing.loads(request.POST.get('confirmation', ''), salt='inventory.box-opening', max_age=1800)
            if token['identity'] != identity:
                raise signing.BadSignature
            opening, created = open_box(
                organization=organization, actor=request.user, support_session=support,
                rule_id=rule.pk, request_key=token['key'], previous_opening_id=token['previous'],
                requested_meters=int(required_length) if len(required_length) <= 10 and required_length.isascii() and required_length.isdigit() else (0 if required_length else None),
            )
        except (signing.BadSignature, KeyError):
            error = 'Your confirmation expired. Review the current stock and try again.'
        except InventoryError as exc:
            error = str(exc)
        else:
            if created:
                messages.success(request, f'One box opened. {opening.meters} m added to {rule.meter_product.name}.')
            else:
                messages.info(request, 'This box opening was already recorded.')
            return redirect(return_to)

    previous = latest_opening_id(rule)
    # Refresh balances after reading the posting version so the preview cannot accept a newer opening.
    rule = get_object_or_404(rules, pk=pk)
    boxes = rule.box_product.available_stock
    meters = rule.meter_product.available_stock
    return render(request, 'inventory/box_opening_confirm.html', {
        'rule': rule, 'boxes': boxes, 'meters': meters, 'boxes_after': boxes - 1,
        'meters_after': meters + rule.meters_per_box, 'requested_meters': required_length,
        'return_to': return_to, 'error': error,
        'confirmation': signing.dumps(
            {'identity': identity, 'key': str(uuid4()), 'previous': previous}, salt='inventory.box-opening',
        ),
    }, status=400 if error else 200)
