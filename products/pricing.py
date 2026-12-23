from __future__ import annotations

from decimal import Decimal

from django.db import transaction
from django.core.exceptions import ValidationError

from users.permissions import PermissionCode, has_tenant_permission


COST_PRECISION = Decimal('0.000001')


class BelowCostError(ValueError):
    pass


def resolve_sale_category(*, product, category, customer):
    # Pack sales postdate the old retail mode. They always use the current
    # customer categories, even when added to a cart created under that mode.
    if category == 'customer_tier' or (category == 'retail' and product.packaging_enabled):
        return customer.default_sale_pricing_category if customer else 'standard'
    return category


def catalog_sale_price(*, product, category, quantity, packaging=None, package_quantity=None):
    """Return the catalog price and the tier actually used."""
    if category == 'wholesale':
        if packaging is not None:
            if packaging.qualifies_for_wholesale(base_quantity=quantity, package_quantity=package_quantity):
                return packaging.wholesale_price, category
        elif product.allow_wholesale and product.wholesale_price is not None and quantity >= product.wholesale_min_quantity:
            return product.wholesale_price, category
        category = 'standard'
    if packaging is not None:
        return packaging.price_for_sale_category(sale_pricing_category=category, base_quantity=quantity), category
    return product.price_for_sale_category(sale_pricing_category=category, quantity=quantity), category


def cost_floor_for(product) -> Decimal:
    """Return the authoritative same-sales-unit cost without mutating inventory."""
    return cost_floor_details(product)[0]


def cost_floor_details(product) -> tuple[Decimal, bool]:
    """Return the cost floor and whether positive movement-backed stock sets it."""
    from inventory.models import InventoryBalance, StockMovement

    balance = InventoryBalance.objects.unscoped().filter(
        tenant_id=product.tenant_id, product_id=product.pk, quantity__gt=0,
    ).first() if product.pk else None
    if balance is not None and StockMovement.objects.unscoped().filter(
        tenant_id=product.tenant_id, product_id=product.pk,
    ).exists():
        return Decimal(balance.average_cost).quantize(COST_PRECISION), True
    return Decimal(product.buying_price or 0).quantize(COST_PRECISION), False


def can_view_cost(*, actor, organization) -> bool:
    return bool(actor and has_tenant_permission(actor, organization, PermissionCode.COST_REPORT_VIEW))


def below_cost_message(*, product, net_unit_price: Decimal, actor=None, organization=None) -> str:
    if organization is not None and can_view_cost(actor=actor, organization=organization):
        unit = product.get_measure_unit_display()
        return (
            f'Net selling price TZS {net_unit_price:,.2f} per {unit} must be greater than '
            f'the current cost of TZS {cost_floor_for(product):,.2f} per {unit}.'
        )
    return 'This price is below the minimum allowed selling price. Ask an authorized manager to review the product pricing.'


def validate_net_unit_price(*, product, quantity, unit_price, line_discount=Decimal('0'),
                            allocated_document_discount=Decimal('0'), actor=None, organization=None, base_quantity=None):
    quantity = Decimal(quantity or 0)
    if not quantity.is_finite() or quantity <= 0:
        raise BelowCostError('Sale quantity must be greater than zero.')
    if quantity != quantity.to_integral_value():
        from inventory.models import BoxOpeningRule

        if BoxOpeningRule.includes_product(product):
            raise BelowCostError('Sell linked box and meter SKUs in whole quantities.')
    divisor = Decimal(base_quantity) if base_quantity is not None else quantity
    if not divisor.is_finite() or divisor <= 0:
        raise BelowCostError('Base quantity must be finite and greater than zero.')
    net = (
        quantity * Decimal(unit_price or 0)
        - Decimal(line_discount or 0)
        - Decimal(allocated_document_discount or 0)
    ) / divisor
    floor = cost_floor_for(product)
    if net <= floor:
        raise BelowCostError(below_cost_message(
            product=product, net_unit_price=net, actor=actor, organization=organization,
        ))
    return net


def underpriced_categories(product) -> list[str]:
    floor = cost_floor_for(product)
    prices = [('Standard', product.selling_price), ('Technician', product.effective_technician_price)]
    if product.allow_wholesale and product.wholesale_price is not None:
        prices.append(('Wholesale', product.wholesale_price))
    return [label for label, price in prices if price is not None and Decimal(price) <= floor]


@transaction.atomic
def update_standard_selling_price(*, product_id, organization, price, actor, membership=None) -> Decimal:
    """Update only a tenant product's current standard price, preserving purchase history."""
    from .models import Product

    if not has_tenant_permission(actor, organization, PermissionCode.PRODUCTS_UPDATE, membership=membership):
        raise ValidationError('You do not have permission to change product prices.')
    product = Product.objects.select_for_update().filter(tenant=organization).get(pk=product_id)
    price = Decimal(price).quantize(Decimal('0.01'))
    floor = cost_floor_for(product)
    if price <= floor:
        raise ValidationError('Standard selling price must be greater than the current cost per sales unit.')
    previous = product.selling_price
    if previous == price:
        return price
    product.selling_price = price
    product.save(update_fields=['selling_price'])
    from inventory.services import audit
    audit(
        organization=organization, actor=actor, action='inventory.product.standard_price_updated',
        obj=product, old_value={'selling_price': str(previous)},
        new_value={'selling_price': str(price)},
    )
    return price
