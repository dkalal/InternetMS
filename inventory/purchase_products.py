from decimal import Decimal

from django.db.models import Prefetch

from products.models import ProductPackaging


def packaging_prefetch(organization):
    return Prefetch('packaging_definitions', queryset=ProductPackaging.objects.unscoped().filter(
        tenant=organization, is_active=True, unit__is_active=True, unit__tenant=organization).select_related('unit').order_by('pk'),
        to_attr='available_purchase_packages')


def packaging_meta(product, *, include_cost=False):
    from .packaging_receipts import packaging_options
    options = packaging_options(product)
    if include_cost:
        for option in options:
            option['estimated_buying_cost'] = str(product.buying_price * Decimal(option['factor']))
    return {'packaging_enabled': product.packaging_enabled, 'packaging_version': product.packaging_version,
            'packaging_options': options}


def purchase_product_result(product, *, include_cost=False):
    return {
        'id': product.pk,
        'text': str(product),
        'name': product.name,
        'sku': product.sku,
        'unit': product.sales_unit.label if product.sales_unit_id else product.get_measure_unit_display(),
        'unit_id': product.sales_unit_id,
        'brand': product.brand,
        'model_number': product.model_number,
        'serialized': product.is_serialized,
        'expiry': product.track_expiry,
        'selling_price': str(product.selling_price),
        **packaging_meta(product, include_cost=include_cost),
        **({'buying_price': str(product.buying_price)} if include_cost else {}),
    }
