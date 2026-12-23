"""Open one physical box into a separately traceable continuous roll."""
from decimal import Decimal
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q

from products.models import Product
from products.packaging import authorize as authorize_stock_configuration
from users.models import TenantMembership
from users.permissions import PermissionCode, has_tenant_permission, membership_for

from .models import BoxOpening, BoxOpeningRule, InventoryBalance, StockMovement
from .services import InventoryError, InventoryService, audit, cost


def authorize_opening(*, organization, actor, support_session=None):
    if not actor or not actor.is_authenticated or not actor.is_active or not organization.is_active:
        raise PermissionDenied('An active tenant membership is required.')
    membership = membership_for(actor, organization)
    if support_session is not None or (membership and membership.base_role == TenantMembership.BaseRole.SUPER_ADMIN):
        membership = authorize_stock_configuration(organization=organization, actor=actor, support_session=support_session)
    if not has_tenant_permission(actor, organization, PermissionCode.INVENTORY_OPEN_BOX, membership=membership):
        raise PermissionDenied('You do not have permission to open stock boxes.')


def _locked_pair(organization, box_id, meter_id):
    if box_id == meter_id:
        raise InventoryError('Choose two different SKUs.')
    products = {
        product.pk: product for product in Product.objects.unscoped().filter(
            pk__in=(box_id, meter_id), tenant=organization, organization=organization,
        ).select_for_update().order_by('pk')
    }
    if len(products) != 2:
        raise PermissionDenied('Product unavailable in the active business.')
    return products[box_id], products[meter_id]


def validate_box_opening_product(organization, product):
    if (not product.is_active or product.item_type != Product.ItemType.PHYSICAL
            or not product.track_stock or product.is_serialized or product.track_expiry
            or product.packaging_enabled or not product.sku):
        raise InventoryError('Use active quantity-tracked SKUs without serial, expiry, or multi-unit packaging tracking.')
    if not product.sales_unit_id or not product.sales_unit.is_active or product.sales_unit.tenant_id != organization.pk:
        raise InventoryError('Both products need an active inventory unit from this business.')


def _validate_pair(organization, box, meter):
    for product in (box, meter):
        validate_box_opening_product(organization, product)
    if box.sales_unit_id == meter.sales_unit_id:
        raise InventoryError('The box SKU and meter SKU must have different inventory units.')


def _verified_quantity(organization, product):
    balance = InventoryBalance.objects.unscoped().filter(product=product).first()
    if balance and (balance.tenant_id != organization.pk or balance.organization_id != organization.pk):
        raise PermissionDenied('Inventory balance unavailable in the active business.')
    quantity = balance.quantity if balance else Decimal(0)
    if (not quantity.is_finite() or quantity < 0 or quantity != quantity.to_integral_value()
            or quantity != product.quantity or quantity != product.stock):
        raise InventoryError('Reconcile the recorded stock before using box opening.')
    return quantity


@transaction.atomic
def configure_box_opening(*, organization, actor, box_id, meter_id, meters_per_box, support_session=None):
    authorize_stock_configuration(
        organization=organization, actor=actor, stock=True, support_session=support_session,
    )
    if type(meters_per_box) is not int or not 1 <= meters_per_box <= 2147483647:
        raise InventoryError('Enter a positive whole number of meters per box.')
    box, meter = _locked_pair(organization, box_id, meter_id)
    _validate_pair(organization, box, meter)
    existing = BoxOpeningRule.objects.unscoped().filter(
        Q(box_product__in=(box, meter)) | Q(meter_product__in=(box, meter)),
    ).first()
    if existing:
        if (existing.tenant_id == organization.pk and existing.organization_id == organization.pk
                and existing.box_product_id == box_id and existing.meter_product_id == meter_id
                and existing.meters_per_box == meters_per_box):
            return existing
        raise InventoryError('One of these SKUs is already linked to a box-opening rule.')

    _verified_quantity(organization, box)
    if _verified_quantity(organization, meter):
        raise InventoryError('The meter SKU must start with zero stock.')
    return _create_rule(organization=organization, actor=actor, box=box, meter=meter, meters_per_box=meters_per_box)


def _create_rule(*, organization, actor, box, meter, meters_per_box):
    rule = BoxOpeningRule.objects.create(
        tenant=organization, organization=organization, box_product=box, meter_product=meter,
        meters_per_box=meters_per_box,
    )
    audit(organization=organization, actor=actor, action='inventory.box_opening.configured', obj=rule,
          new_value={'box_sku': box.sku, 'meter_sku': meter.sku, 'meters_per_box': meters_per_box})
    return rule


@transaction.atomic
def open_box(*, organization, actor, rule_id, request_key, previous_opening_id, support_session=None, requested_meters=None):
    authorize_opening(organization=organization, actor=actor, support_session=support_session)
    try:
        request_key = UUID(str(request_key))
    except (TypeError, ValueError) as exc:
        raise InventoryError('Reload the confirmation and try again.') from exc

    rule = BoxOpeningRule.objects.unscoped().filter(pk=rule_id, tenant=organization, organization=organization).first()
    if rule is None:
        raise PermissionDenied('Box opening is unavailable in the active business.')
    box, meter = _locked_pair(organization, rule.box_product_id, rule.meter_product_id)
    prior = BoxOpening.objects.unscoped().filter(tenant=organization, request_key=request_key).first()
    if prior is not None:
        if prior.rule_id != rule.pk or prior.created_by_id != actor.pk or prior.requested_meters != requested_meters:
            raise InventoryError('Reload the confirmation and try again.')
        return prior, False
    if requested_meters is not None and (type(requested_meters) is not int or not 1 <= requested_meters <= rule.meters_per_box):
        raise InventoryError('Enter a whole continuous length within one box capacity.')
    _validate_pair(organization, box, meter)
    if latest_opening_id(rule) != previous_opening_id:
        raise InventoryError('Another opening was recorded. Review the current stock before trying again.')
    balances = {}
    for product in sorted((box, meter), key=lambda item: item.pk):
        _, balances[product.pk] = InventoryService._locked_product_and_balance(
            organization=organization, product_id=product.pk,
        )
    box_balance, meter_balance = balances[box.pk], balances[meter.pk]
    from .cable_rolls import verified_rolls
    meter_quantity = _verified_quantity(organization, meter)
    rolls = verified_rolls(organization=organization, product=meter, quantity=meter_quantity)
    if meter_quantity:
        if requested_meters is None:
            raise InventoryError('Use the remaining meters or confirm the required continuous length before opening another box.')
        if type(requested_meters) is not int or not 1 <= requested_meters <= rule.meters_per_box:
            raise InventoryError('Enter a whole continuous length within one box capacity.')
        if any(roll.remaining_meters >= requested_meters for roll in rolls):
            raise InventoryError('An existing roll can supply this continuous length. Use that roll first.')
    if _verified_quantity(organization, box) < 1:
        raise InventoryError('No sealed box is available to open.')

    if not box_balance.average_cost.is_finite() or box_balance.average_cost < 0:
        raise InventoryError('Ask a manager to reconcile the box inventory valuation.')
    meters = rule.meters_per_box
    transferred_cost = box_balance.average_cost
    meter_cost = cost(transferred_cost / meters)
    try:
        with transaction.atomic():
            opening = BoxOpening.objects.create(
                tenant=organization, organization=organization, rule=rule, request_key=request_key,
                meters=meters, transferred_cost=transferred_cost, created_by=actor, requested_meters=requested_meters,
            )
    except IntegrityError as exc:
        if BoxOpening.objects.unscoped().filter(tenant=organization, request_key=request_key).exists():
            raise InventoryError('Reload the confirmation and try again.') from exc
        raise
    from .models import CableRoll
    CableRoll.objects.create(tenant=organization, organization=organization, opening=opening,
                             remaining_meters=meters, remaining_cost=transferred_cost)
    combined_cost = sum((roll.remaining_cost for roll in rolls), Decimal(0)) + transferred_cost
    combined_meter_cost = cost(combined_cost / (meter_quantity + meters))
    for product, balance, delta, movement_type, unit_cost in (
        (box, box_balance, -1, StockMovement.MovementType.BOX_OPEN_OUT, transferred_cost),
        (meter, meter_balance, meters, StockMovement.MovementType.BOX_OPEN_IN, meter_cost),
    ):
        balance.quantity += delta
        balance.average_cost = combined_meter_cost if product.pk == meter.pk else unit_cost
        balance.save(update_fields=['quantity', 'average_cost', 'updated_at'])
        InventoryService._sync_legacy_stock(product, balance)
        StockMovement.objects.create(
            tenant=organization, organization=organization, product=product, movement_type=movement_type,
            quantity=delta, balance_after=balance.quantity, unit_cost=unit_cost, box_opening=opening,
            created_by=actor,
        )
    audit(organization=organization, actor=actor, action='inventory.box_opening.posted', obj=opening,
          old_value={'boxes': int(box_balance.quantity) + 1, 'meters': int(meter_quantity)},
          new_value={'box_sku': box.sku, 'meter_sku': meter.sku,
                     'boxes': int(box_balance.quantity), 'meters': int(meter_quantity) + meters})
    return opening, True


def latest_opening_id(rule):
    return BoxOpening.objects.unscoped().filter(
        tenant_id=rule.tenant_id, organization_id=rule.tenant_id, rule=rule,
    ).order_by('-pk').values_list('pk', flat=True).first()
