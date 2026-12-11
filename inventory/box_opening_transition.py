"""Reclassify verified commercial-container stock into a box-opening pair."""
from decimal import Decimal, ROUND_CEILING
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import transaction

from audit.models import AuditLog
from products import packaging as policy
from products.creation import save_purchase_product
from products.models import Product, ProductPackaging
from users.permissions import PermissionCode, has_tenant_permission

from .box_opening import _create_rule, _validate_pair
from .models import BoxOpeningRule, Cart, CartLine, PackagingActivation, StockAdjustment, StockContainer, StockMovement
from .packaging import _balance, _open_documents
from .services import CartService, InventoryError, InventoryService, audit, money


@transaction.atomic
def transition_to_box_opening(*, organization, actor, meter_id, package_id, expected_version,
                              expected_boxes, expected_meters, draft_ids, request_key, reason):
    membership = policy.authorize(organization=organization, actor=actor, stock=True)
    if not has_tenant_permission(actor, organization, PermissionCode.PRODUCTS_CREATE, membership=membership):
        raise PermissionDenied('Product creation permission is required.')
    reason = reason.strip()
    if not reason or len(reason) > 500:
        raise InventoryError('Supply a reconciliation reason of at most 500 characters.')
    key = UUID(str(request_key))
    boxes = policy.whole_quantity(expected_boxes, label='Sealed boxes')
    meters = policy.whole_quantity(expected_meters, label='Opened meters', allow_zero=True)
    if boxes > 2000:
        raise InventoryError('Reconcile at most 2,000 sealed boxes per transition.')
    draft_ids = sorted(set(draft_ids))
    scope = {'tenant': organization, 'organization': organization}
    request = {
        'request_key': str(key), 'meter_id': meter_id, 'package_id': package_id, 'version': expected_version,
        'boxes': int(boxes), 'meters': int(meters), 'draft_ids': draft_ids, 'reason': reason,
    }
    type(organization).objects.select_for_update(no_key=True).get(pk=organization.pk)
    prior = AuditLog.objects.unscoped().filter(
        **scope, action='inventory.box_opening.transitioned', metadata__request__request_key=str(key),
    ).first()
    if prior:
        if prior.actor_id != actor.pk or prior.metadata['request'] != request:
            raise InventoryError('This request key was used for a different transition.')
        return BoxOpeningRule.objects.unscoped().get(**scope, pk=prior.object_id)

    cart_ids = CartLine.objects.unscoped().filter(
        tenant=organization, product_id=meter_id, cart__status=Cart.Status.DRAFT,
    ).order_by('cart_id').values_list('cart_id', flat=True).distinct()
    drafts = list(Cart.objects.unscoped().select_for_update().filter(**scope, pk__in=cart_ids).order_by('pk'))
    if [cart.pk for cart in drafts] != draft_ids:
        raise InventoryError('The listed drafts do not match this product’s current drafts. Review them before proceeding.')
    meter = policy.locked_product(organization=organization, product_id=meter_id)
    if not meter.is_active or not meter.packaging_enabled or meter.track_expiry or meter.packaging_version != expected_version:
        raise InventoryError('The meter SKU or its packaging configuration has changed. Review the transition again.')
    package = ProductPackaging.objects.unscoped().filter(
        pk=package_id, tenant=organization, product=meter, is_active=True,
        unit__tenant=organization, unit__organization=organization, unit__is_active=True,
    ).select_related('unit').first()
    if package is None or package.unit_id == meter.sales_unit_id or package.factor > 2147483647:
        raise InventoryError('Select a valid active box packaging revision for this meter SKU.')
    factor = int(package.factor)
    if meters >= factor:
        raise InventoryError('The opened meter remainder must be smaller than one sealed box.')

    for cart in drafts:
        lines = CartLine.objects.unscoped().filter(cart=cart)
        if lines.exclude(tenant=organization, product=meter).exists():
            raise InventoryError('Resolve carts with other items before transitioning this product.')
        CartService.abandon(organization=organization, cart_id=cart.pk, actor=actor, membership=membership, reason=reason)
    _open_documents(meter)
    meter_balance, quantity, unit_cost = _balance(meter)
    box_meters = boxes * factor
    if meter_balance is None or quantity != box_meters + meters or not unit_cost.is_finite() or unit_cost < 0:
        raise InventoryError('The counted stock and recorded valuation need reconciliation.')
    if StockContainer.objects.unscoped().filter(product=meter).exclude(**scope).exists():
        raise PermissionDenied('Container ownership requires review.')
    containers = list(StockContainer.objects.unscoped().filter(
        **scope, product=meter, remaining_quantity__gt=0,
    ).select_for_update().order_by('pk')[:int(boxes) + 2])
    sealed = [row for row in containers if row.state == StockContainer.State.SEALED]
    opened = [row for row in containers if row.state == StockContainer.State.OPENED]
    if (
        len(containers) != int(boxes) + bool(meters) or len(sealed) != boxes or len(opened) != bool(meters)
        or any(row.packaging_id != package.pk or row.remaining_quantity != factor
               or row.expiry_date or row.capacity != factor for row in sealed)
        or any(row.packaging_id != package.pk or row.remaining_quantity != meters
               or row.expiry_date or row.capacity != factor or row.opened_at is None for row in opened)
    ):
        raise InventoryError('The physical register must match the counted intact boxes and single opened remainder.')

    box_cost = unit_cost * factor
    if box_cost >= Decimal('10000000000') or money(quantity * unit_cost) != money(boxes * box_cost) + money(meters * unit_cost):
        raise InventoryError('The split cannot preserve the stored and reported acquisition value. Review valuation.')
    wholesale_min = package.wholesale_min_packs or (meter.wholesale_min_quantity / factor).to_integral_value(rounding=ROUND_CEILING)
    category = meter.catalog_category
    if category and not category.allowed_units.filter(pk=package.unit_id).exists():
        category = None
    box_suffix = f' ({factor} m box)'
    box = save_purchase_product(Product(
        name=meter.name[:200 - len(box_suffix)] + box_suffix, category=meter.category, catalog_category=category,
        sales_unit=package.unit, description=meter.description, brand=meter.brand, model_number=meter.model_number,
        image=meter.image.name, tax_eligible=meter.tax_eligible, quantity=0, stock=0,
        buying_price=box_cost, selling_price=package.standard_price, technician_price=package.technician_price,
        allow_wholesale=meter.allow_wholesale and package.wholesale_price is not None,
        wholesale_price=package.wholesale_price, wholesale_min_quantity=max(1, wholesale_min),
    ), organization=organization, actor=actor)
    _, box_balance = InventoryService._locked_product_and_balance(organization=organization, product_id=box.pk)

    for row in containers:
        row.state = StockContainer.State.DEPLETED
        row.remaining_quantity = 0
        row._container_service_update = True
        row.save(update_fields=['state', 'remaining_quantity'])
    deactivation = PackagingActivation.objects.create(
        **scope, product=meter, request_key=key, fingerprint=str(key), enabled=False,
        version=expected_version + 1, reason=reason, base_quantity=meters,
        average_cost=unit_cost, inventory_value=money(meters * unit_cost), created_by=actor,
    )
    meter.packaging_enabled = False
    meter.packaging_version = deactivation.version
    meter._packaging_service_update = True
    meter.save(update_fields=['packaging_enabled', 'packaging_version'])
    _validate_pair(organization, box, meter)
    rule = _create_rule(organization=organization, actor=actor, box=box, meter=meter, meters_per_box=factor)

    reference = f'BOX-TRANSFER-{rule.pk}'
    movement_ids = []
    for product, balance, delta, remaining, movement_type in (
        (meter, meter_balance, -box_meters, meters, StockMovement.MovementType.ADJUSTMENT_OUT),
        (box, box_balance, boxes, boxes, StockMovement.MovementType.ADJUSTMENT_IN),
    ):
        balance.quantity = remaining
        balance.save(update_fields=['quantity', 'updated_at'])
        InventoryService._sync_legacy_stock(product, balance)
        adjustment = StockAdjustment.objects.create(
            **scope, product=product, quantity_delta=delta, reason=StockAdjustment.Reason.CORRECTION,
            notes=f'{reference} — {reason}', created_by=actor,
        )
        movement = StockMovement.objects.create(
            **scope, product=product, quantity=delta, balance_after=remaining, unit_cost=balance.average_cost,
            movement_type=movement_type, adjustment=adjustment, batch_reference=reference, created_by=actor,
        )
        movement_ids.append(movement.pk)
    audit(
        organization=organization, actor=actor, action='inventory.box_opening.transitioned', obj=rule,
        old_value={'meter_sku': meter.sku, 'meters': int(quantity)},
        new_value={'box_sku': box.sku, 'boxes': int(boxes), 'meter_sku': meter.sku, 'meters': int(meters)},
        metadata={'request': request, 'reference': reference, 'movement_ids': movement_ids,
                  'sealed_container_ids': [row.pk for row in sealed], 'opened_container_ids': [row.pk for row in opened],
                  'deactivation_id': deactivation.pk, 'inventory_value': str(money(quantity * unit_cost))},
    )
    return rule
