from urllib.parse import urlsplit
from uuid import uuid4

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import Resolver404, resolve, reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods

from products.models import Product
from products.packaging import authorize as authorize_stock_configuration
from users.tenancy import require_organization

from .box_opening import authorize_opening, configure_box_opening, latest_opening_id, open_box
from .models import BoxOpeningRule
from .services import InventoryError


class BoxOpeningRuleForm(forms.Form):
    meter_sku = forms.CharField(label='Meter SKU', max_length=100, help_text='Enter the SKU of the product sold by the meter.')
    meters_per_box = forms.IntegerField(label='Meters per sealed box', min_value=1, max_value=2147483647)


@login_required
@require_http_methods(['GET', 'POST'])
def configure(request, pk):
    organization = require_organization(request)
    support = getattr(request, 'support_access', None)
    authorize_stock_configuration(organization=organization, actor=request.user, stock=True, support_session=support)
    products = Product.objects.filter(tenant=organization, organization=organization)
    box = get_object_or_404(products, pk=pk)
    rule = BoxOpeningRule.objects.filter(tenant=organization, box_product=box).select_related('meter_product').first()
    form = BoxOpeningRuleForm(request.POST if request.method == 'POST' else None)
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
    return render(request, 'inventory/box_opening_rule.html', {'box': box, 'rule': rule, 'form': form})


def _return_to(request, fallback):
    candidate = request.POST.get('next') if request.method == 'POST' else request.GET.get('next')
    if candidate and candidate.startswith('/') and url_has_allowed_host_and_scheme(candidate, allowed_hosts=set()):
        try:
            match = resolve(urlsplit(candidate).path)
        except (Resolver404, ValueError):
            pass
        else:
            if match.view_name in {'inventory:cart_detail', 'inventory:cart_workspace'}:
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
    if request.method == 'POST':
        try:
            token = signing.loads(request.POST.get('confirmation', ''), salt='inventory.box-opening', max_age=1800)
            if token['identity'] != identity:
                raise signing.BadSignature
            opening, created = open_box(
                organization=organization, actor=request.user, support_session=support,
                rule_id=rule.pk, request_key=token['key'], previous_opening_id=token['previous'],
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
        'return_to': return_to, 'error': error,
        'confirmation': signing.dumps(
            {'identity': identity, 'key': str(uuid4()), 'previous': previous}, salt='inventory.box-opening',
        ),
    }, status=400 if error else 200)
