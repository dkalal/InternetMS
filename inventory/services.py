from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from audit.models import AuditLog
from billing.models import BillingDocument, BillingLineItem
from customers.models import Customer
from products.models import Product

from .models import (
    Cart,
    CartLine,
    CartSerialSelection,
    DocumentSerialSelection,
    InventoryBalance,
    InventorySale,
    InventorySaleLine,
    InventorySettings,
    Purchase,
    PurchaseLine,
    StockAdjustment,
    BoxOpening,
    BoxOpeningRule,
    StockMovement,
    StockUnit,
)


MONEY = Decimal('0.01')
COST = Decimal('0.000001')
QUANTITY = Decimal('0.000001')


class InventoryError(Exception):
    pass


def money(value) -> Decimal:
    return Decimal(value or 0).quantize(MONEY, rounding=ROUND_HALF_UP)


def cost(value) -> Decimal:
    return Decimal(value or 0).quantize(COST, rounding=ROUND_HALF_UP)


def stock_quantity(value) -> Decimal:
    return Decimal(value or 0).quantize(QUANTITY, rounding=ROUND_HALF_UP)


def audit(*, organization, actor, action, obj, old_value=None, new_value=None, metadata=None):
    return AuditLog.objects.create(
        organization=organization,
        tenant=organization,
        actor=actor,
        performed_by=actor,
        action=action,
        action_type=action,
        object_type=obj.__class__.__name__,
        object_id=str(obj.pk),
        document_id=str(obj.pk),
        old_value=old_value or {},
        new_value=new_value or {},
        metadata=metadata or {},
        performed_at=timezone.now(),
    )


class InventoryService:
    @classmethod
    def _locked_product_and_balance(cls, *, organization, product_id, packaging_receipt=False):
        product = Product.objects.unscoped().select_for_update().filter(pk=product_id).first()
        if product is None:
            raise InventoryError('Invalid product.')
        if product.tenant_id != organization.id or product.organization_id != organization.id:
            raise PermissionDenied('Cross-tenant inventory access denied.')
        if product.packaging_enabled and not packaging_receipt:
            raise InventoryError('Packaging stock writes are unavailable until the receiving and sales workflows are verified.')
        legacy_quantity = max(Decimal(str(product.quantity or 0)), Decimal(str(product.stock or 0)), Decimal('0.00'))
        balance, created = InventoryBalance.objects.unscoped().get_or_create(
            product=product,
            defaults={
                'organization': organization,
                'tenant': organization,
                'quantity': legacy_quantity,
                'average_cost': cost(product.buying_price),
            },
        )
        if created and legacy_quantity > 0:
            StockMovement.objects.create(
                organization=organization,
                tenant=organization,
                product=product,
                movement_type=StockMovement.MovementType.OPENING,
                quantity=legacy_quantity,
                balance_after=legacy_quantity,
                unit_cost=cost(product.buying_price),
                created_by=None,
            )
        balance = InventoryBalance.objects.unscoped().select_for_update().get(pk=balance.pk)
        if balance.tenant_id != organization.pk or balance.organization_id != organization.pk:
            raise PermissionDenied('Cross-tenant inventory balance denied.')
        if product.packaging_enabled:
            average = Decimal(balance.average_cost)
            if not average.is_finite() or average < 0 or average >= Decimal('10000000000'):
                raise InventoryError('Inventory valuation requires reconciliation before this stock operation.')
            from .models import StockContainer
            containers = StockContainer.objects.unscoped().filter(product=product)
            if containers.exclude(tenant=organization, organization=organization).exists():
                raise PermissionDenied('Container ownership requires review.')
            quantity = containers.aggregate(q=Sum('remaining_quantity'))['q'] or Decimal('0')
            if quantity != balance.quantity:
                raise InventoryError('Physical containers and aggregate stock do not reconcile. Ask a manager to review before receiving.')
        return product, balance

    @staticmethod
    def _sync_legacy_stock(product, balance):
        if product.packaging_enabled:
            from django.db import connection
            maximum = connection.ops.integer_field_range(Product._meta.get_field('stock').get_internal_type())[1]
            if maximum is not None and balance.quantity > maximum:
                raise InventoryError('Base stock exceeds the supported catalog stock limit. Split or reduce this receipt/correction before posting.')
        whole_stock = max(int(balance.quantity), 0)
        Product.objects.unscoped().filter(pk=product.pk).update(quantity=balance.quantity, stock=whole_stock)

    @classmethod
    @transaction.atomic
    def confirm_purchase(cls, *, organization, purchase_id: int, actor, support_session=None):
        purchase = (
            Purchase.objects.unscoped()
            .select_for_update()
            .select_related('supplier')
            .filter(pk=purchase_id)
            .first()
        )
        if purchase is None or purchase.tenant_id != organization.id:
            raise PermissionDenied('Purchase is not available in the active tenant.')
        if purchase.supplier.tenant_id != organization.pk or purchase.supplier.organization_id != organization.pk:
            raise PermissionDenied('Supplier unavailable in the active tenant.')
        if purchase.lines.filter(unit_factor__isnull=False).exists():
            from products.packaging import authorize
            from users.permissions import PermissionCode, has_tenant_permission
            membership = authorize(organization=organization, actor=actor, support_session=support_session)
            if not has_tenant_permission(actor, organization, PermissionCode.PURCHASE_CONFIRM, membership=membership):
                raise PermissionDenied('Receiving permission is required.')
        if purchase.status == Purchase.Status.CONFIRMED:
            return purchase
        if purchase.status != Purchase.Status.DRAFT:
            raise InventoryError('Only draft purchases can be confirmed.')

        from .purchase_batch import apply_purchase_batch
        from .purchase_import import ImportInputError
        from users.permissions import membership_for
        proposals = list(purchase.product_proposals.select_for_update().filter(tenant=organization))
        if proposals:
            # Serialize tenant SKU allocation and revalidation with other imports.
            type(organization).objects.select_for_update().get(pk=organization.pk)
            try:
                apply_purchase_batch(
                    purchase=purchase, rows=[row for proposal in proposals for row in proposal.rows],
                    organization=organization, actor=actor,
                    membership=membership_for(actor, organization), receiving=True,
                )
            except (ImportInputError, ValidationError) as exc:
                raise InventoryError(f'Proposed products need review before receiving: {exc}') from exc
            purchase.product_proposals.filter(tenant=organization).delete()

        lines = list(purchase.lines.select_related('product').order_by('product_id', 'id'))
        if not lines:
            raise InventoryError('Add at least one purchase line before confirmation.')

        # Lock the complete product set before validating conversion/configuration.
        product_ids = sorted({line.product_id for line in lines})
        locked_products = {p.pk: p for p in Product.objects.unscoped().select_for_update().filter(
            tenant=organization, pk__in=product_ids).order_by('pk')}
        if len(locked_products) != len(product_ids) or any(line.tenant_id != organization.pk for line in lines):
            raise PermissionDenied('Cross-tenant purchase line denied.')
        commercial = any(p.packaging_enabled for p in locked_products.values())
        if commercial and not purchase.lines.filter(unit_factor__isnull=False).exists():
            raise InventoryError('Activated products require reviewed commercial purchase snapshots.')
        box_rules = BoxOpeningRule.objects.unscoped().filter(tenant=organization)
        box_ids = set(box_rules.filter(box_product_id__in=product_ids).values_list('box_product_id', flat=True))
        meter_ids = set(box_rules.filter(meter_product_id__in=product_ids).values_list('meter_product_id', flat=True))
        container_count = 0
        normalized_serials: dict[int, list[str]] = {}
        seen_serials: set[str] = set()
        for line in lines:
            product = locked_products[line.product_id]
            if product.pk in meter_ids:
                raise InventoryError('Receive sealed boxes under the box SKU. Meter stock comes from opening a box.')
            if product.pk in box_ids and (not line.quantity.is_finite() or line.quantity != line.quantity.to_integral_value()):
                raise InventoryError('Receive this box SKU in whole boxes.')
            if product.packaging_enabled:
                from .packaging_receipts import validate_receipt_line
                try:
                    container_count += validate_receipt_line(organization=organization, line=line, product=product)
                except ValidationError as exc:
                    raise InventoryError('; '.join(exc.messages)) from exc
            elif line.unit_factor is not None:
                raise InventoryError('Commercial snapshots require an activated product.')
            if container_count > 2000:
                raise InventoryError('Receive at most 2,000 physical containers per purchase.')
            if product.tenant_id != organization.id:
                raise PermissionDenied('Cross-tenant purchase product denied.')
            if product.item_type == Product.ItemType.SERVICE or not product.track_stock:
                raise InventoryError(f'{product.name} is a service/non-stock item and cannot be received.')
            if line.quantity <= 0 or line.unit_cost < 0:
                raise InventoryError('Purchase quantities must be positive and costs cannot be negative.')
            serials = [serial.strip().upper() for serial in line.parsed_serial_numbers()]
            if product.is_serialized:
                if line.quantity != line.quantity.to_integral_value():
                    raise InventoryError(f'{product.name} requires a whole-number quantity.')
                if len(serials) != int(line.quantity):
                    raise InventoryError(f'{product.name} requires exactly {int(line.quantity)} serial numbers.')
                if len(set(serials)) != len(serials):
                    raise InventoryError(f'Duplicate serial numbers were entered for {product.name}.')
                duplicates_across_lines = seen_serials.intersection(serials)
                if duplicates_across_lines:
                    raise InventoryError('Duplicate serial numbers were entered across purchase lines.')
                seen_serials.update(serials)
            elif serials:
                raise InventoryError(f'{product.name} is quantity-based and must not have serial numbers.')
            if product.track_expiry and not line.expiry_date:
                raise InventoryError(f'{product.name} requires an expiry date.')
            normalized_serials[line.pk] = serials

        if seen_serials and StockUnit.objects.unscoped().filter(tenant=organization, serial_number__in=seen_serials).exists():
            raise InventoryError('One or more serial numbers have already been received.')

        total_cost = Decimal('0.00')
        for line in lines:
            product, balance = cls._locked_product_and_balance(organization=organization, product_id=line.product_id, packaging_receipt=locked_products[line.product_id].packaging_enabled)
            old_quantity = balance.quantity
            incoming_cost = cost(line.unit_cost)
            new_quantity = stock_quantity(old_quantity + line.quantity)
            if product.packaging_enabled:
                from products.packaging import whole_quantity
                whole_quantity(new_quantity, label='Resulting stock')
            if new_quantity > 0:
                balance.average_cost = cost(
                    ((old_quantity * balance.average_cost) + line.line_total) / new_quantity
                )
            balance.quantity = new_quantity
            balance.save(update_fields=['quantity', 'average_cost', 'updated_at'])
            cls._sync_legacy_stock(product, balance)
            StockMovement.objects.create(
                organization=organization,
                tenant=organization,
                product=product,
                movement_type=StockMovement.MovementType.PURCHASE_IN,
                quantity=line.quantity,
                balance_after=balance.quantity,
                unit_cost=incoming_cost,
                purchase_line=line,
                batch_reference=line.batch_reference,
                expiry_date=line.expiry_date,
                created_by=actor,
            )
            for serial in normalized_serials[line.pk]:
                StockUnit.objects.create(
                    organization=organization,
                    tenant=organization,
                    product=product,
                    serial_number=serial,
                    status=StockUnit.Status.AVAILABLE,
                    unit_cost=incoming_cost,
                    batch_reference=line.batch_reference,
                    expiry_date=line.expiry_date,
                    received_purchase_line=line,
                )
            if product.packaging_enabled:
                from .packaging_receipts import create_receipt_containers
                create_receipt_containers(organization=organization, line=line, product=product)
            total_cost += line.line_total

        purchase.status = Purchase.Status.CONFIRMED
        purchase.total_cost = money(total_cost)
        purchase.confirmed_by = actor
        purchase.confirmed_at = timezone.now()
        purchase._service_update = True
        purchase.save(update_fields=['status', 'total_cost', 'confirmed_by', 'confirmed_at', 'updated_at'])
        audit(
            organization=organization,
            actor=actor,
            action='inventory.purchase.confirmed',
            obj=purchase,
            new_value={'status': purchase.status, 'total_cost': str(purchase.total_cost)},
            metadata={'line_count': len(lines)},
        )
        return purchase

    @classmethod
    @transaction.atomic
    def cancel_purchase(cls, *, organization, purchase_id: int, actor):
        """Cancel an unposted supplier receipt without ever touching stock."""
        purchase = Purchase.objects.unscoped().select_for_update().filter(pk=purchase_id).first()
        if purchase is None or purchase.tenant_id != organization.id:
            raise PermissionDenied('Purchase is not available in the active tenant.')
        if purchase.status == Purchase.Status.CANCELLED:
            return purchase
        if purchase.status != Purchase.Status.DRAFT:
            raise InventoryError('Only draft purchases can be cancelled. Confirmed stock receipts are immutable.')

        purchase.status = Purchase.Status.CANCELLED
        purchase.save(update_fields=['status', 'updated_at'])
        audit(
            organization=organization, actor=actor, action='inventory.purchase.cancelled', obj=purchase,
            old_value={'status': Purchase.Status.DRAFT}, new_value={'status': Purchase.Status.CANCELLED},
            metadata={'line_count': purchase.lines.count()},
        )
        return purchase

    @classmethod
    @transaction.atomic
    def adjust_stock(
        cls,
        *,
        organization,
        product_id: int,
        quantity_delta: Decimal,
        reason: str,
        actor,
        notes: str = '',
        serial_numbers: list[str] | None = None,
    ):
        if reason not in StockAdjustment.Reason.values:
            raise InventoryError('A valid adjustment reason is required.')
        product, balance = cls._locked_product_and_balance(organization=organization, product_id=product_id)
        raw_quantity = Decimal(str(quantity_delta or 0))
        if BoxOpeningRule.includes_product(product) and (
            not raw_quantity.is_finite() or raw_quantity != raw_quantity.to_integral_value()
        ):
            raise InventoryError('Stock adjustments for linked box and meter SKUs must use whole quantities.')
        quantity_delta = money(raw_quantity)
        if quantity_delta == 0:
            raise InventoryError('Adjustment quantity cannot be zero.')
        if quantity_delta < 0 and BoxOpeningRule.objects.unscoped().filter(tenant=organization, meter_product=product).exists():
            raise InventoryError("Linked meter write-down requires an audited roll reconciliation.")
        if quantity_delta > 0 and BoxOpeningRule.objects.unscoped().filter(tenant=organization, meter_product=product).exists():
            raise InventoryError('Use box opening to increase stock for this meter SKU.')
        if product.item_type == Product.ItemType.SERVICE or not product.track_stock:
            raise InventoryError('Service/non-stock items cannot be adjusted.')
        new_quantity = stock_quantity(balance.quantity + quantity_delta)
        if new_quantity < 0:
            raise InventoryError('Adjustment would make stock negative.')

        serials = [value.strip().upper() for value in (serial_numbers or []) if value.strip()]
        locked_units = []
        if product.is_serialized:
            if abs(quantity_delta) != abs(quantity_delta).to_integral_value():
                raise InventoryError('Serialized adjustments require whole units.')
            if len(serials) != int(abs(quantity_delta)) or len(serials) != len(set(serials)):
                raise InventoryError('Provide one unique serial number for each adjusted serialized unit.')
            if quantity_delta > 0:
                if StockUnit.objects.unscoped().filter(tenant=organization, serial_number__in=serials).exists():
                    raise InventoryError('A serial number has already been received.')
            else:
                locked_units = list(
                    StockUnit.objects.unscoped()
                    .select_for_update()
                    .filter(tenant=organization, product=product, serial_number__in=serials, status=StockUnit.Status.AVAILABLE)
                )
                if len(locked_units) != len(serials):
                    raise InventoryError('Every removed serial must be available for this product.')

        adjustment = StockAdjustment.objects.create(
            organization=organization,
            tenant=organization,
            product=product,
            quantity_delta=quantity_delta,
            reason=reason,
            notes=notes,
            serial_numbers=serials,
            created_by=actor,
        )
        balance.quantity = new_quantity
        if quantity_delta > 0 and balance.quantity == quantity_delta:
            balance.average_cost = cost(product.buying_price)
        balance.save(update_fields=['quantity', 'average_cost', 'updated_at'])
        cls._sync_legacy_stock(product, balance)
        movement_type = (
            StockMovement.MovementType.OPENING
            if reason == StockAdjustment.Reason.OPENING
            else StockMovement.MovementType.ADJUSTMENT_IN if quantity_delta > 0 else StockMovement.MovementType.ADJUSTMENT_OUT
        )
        StockMovement.objects.create(
            organization=organization,
            tenant=organization,
            product=product,
            movement_type=movement_type,
            quantity=quantity_delta,
            balance_after=balance.quantity,
            unit_cost=balance.average_cost,
            adjustment=adjustment,
            created_by=actor,
        )
        if product.is_serialized and quantity_delta > 0:
            for serial in serials:
                StockUnit.objects.create(
                    organization=organization,
                    tenant=organization,
                    product=product,
                    serial_number=serial,
                    status=StockUnit.Status.AVAILABLE,
                    unit_cost=balance.average_cost,
                )
        elif product.is_serialized:
            StockUnit.objects.unscoped().filter(pk__in=[unit.pk for unit in locked_units]).update(status=StockUnit.Status.REMOVED)
        audit(
            organization=organization,
            actor=actor,
            action='inventory.stock.adjusted',
            obj=adjustment,
            new_value={'quantity_delta': str(quantity_delta), 'balance_after': str(balance.quantity), 'reason': reason},
        )
        return adjustment

    @classmethod
    def requires_full_payment(cls, *, organization, invoice: BillingDocument) -> bool:
        if InventorySale.objects.unscoped().filter(tenant=organization, invoice=invoice).exists():
            return True
        return invoice.items.filter(product__isnull=False).exclude(product__sku='').exists()

    @classmethod
    def ensure_invoice_sale(cls, *, organization, invoice: BillingDocument, cart: Cart | None = None):
        if invoice.document_type != BillingDocument.DocumentType.INVOICE:
            return None
        if not invoice.items.filter(product__isnull=False).exclude(product__sku='').exists() and cart is None:
            return None
        sale, _ = InventorySale.objects.unscoped().get_or_create(
            invoice=invoice,
            defaults={'organization': organization, 'tenant': organization, 'cart': cart},
        )
        if cart and sale.cart_id is None:
            sale.cart = cart
            sale.save(update_fields=['cart'])
        return sale

    @classmethod
    @transaction.atomic
    def complete_invoice_sale(cls, *, organization, invoice: BillingDocument, receipt: BillingDocument, actor, support_session=None):
        sale = cls.ensure_invoice_sale(organization=organization, invoice=invoice)
        if sale is None:
            return None
        sale = InventorySale.objects.unscoped().select_for_update().get(pk=sale.pk)
        if sale.stock_deducted:
            return sale

        billing_lines = list(invoice.items.select_related('product').order_by('product_id', 'id'))
        product_lines = [line for line in billing_lines if line.product_id]
        # Acquire the complete product lock set before any container lock.
        products = {p.pk: p for p in Product.objects.unscoped().select_for_update().filter(
            tenant=organization, organization=organization, pk__in=[line.product_id for line in product_lines],
        ).order_by('pk')}
        from .packaging_sales import validate_sale_line, validate_selection, selections_for, post_allocations
        from .models import StockContainer
        container_ids = []
        linked_product_ids = set()
        linked_rules = BoxOpeningRule.objects.unscoped().filter(
            tenant=organization, organization=organization,
        ).filter(Q(box_product_id__in=products) | Q(meter_product_id__in=products))
        for box_id, meter_id in linked_rules.values_list('box_product_id', 'meter_product_id'):
            linked_product_ids.update((box_id, meter_id))
        for line in product_lines:
            if line.product_id not in products:
                raise PermissionDenied('Invoice product unavailable in the active tenant.')
            line.product = products[line.product_id]
            if line.product_id in linked_product_ids and line.quantity != line.quantity.to_integral_value():
                raise InventoryError('Sell linked box and meter products in whole quantities. Review the invoice.')
            if line.product.packaging_enabled or line.unit_factor is not None:
                try:
                    validate_sale_line(organization=organization, line=line)
                except ValidationError as exc:
                    raise InventoryError(str(exc)) from exc
                container_ids.extend(pk for pk, _ in selections_for(line))
        for product in products.values():
            if product.track_stock and product.item_type == Product.ItemType.PHYSICAL:
                cls._locked_product_and_balance(organization=organization, product_id=product.pk, packaging_receipt=product.packaging_enabled)
        locked_containers = {c.pk: c for c in StockContainer.objects.unscoped().select_for_update().filter(
            tenant=organization, organization=organization, pk__in=container_ids).order_by('pk')}
        from .cable_rolls import verified_rolls, choose_roll, allocate_pieces, consume, authorize_sale
        meter_ids = set(linked_rules.values_list('meter_product_id', flat=True))
        if meter_ids.intersection(products):
            authorize_sale(organization=organization, actor=actor, support_session=support_session)
        selected_rolls = {}
        piece_allocations = {}
        for product_id in sorted(meter_ids.intersection(products)):
            product = products[product_id]
            _, balance = cls._locked_product_and_balance(organization=organization, product_id=product_id)
            rolls = verified_rolls(organization=organization, product=product, quantity=balance.quantity)
            entries = [entry for entry in product_lines if entry.product_id == product_id]
            if any(entry.cable_pieces for entry in entries):
                if len(entries) != 1:
                    raise InventoryError('Use one line for this cable product when selling multiple pieces.')
                entry = entries[0]
                allocation = allocate_pieces(rolls, entry.quantity, entry.cable_pieces)
                selected_rolls[product_id] = allocation[0][0]
                piece_allocations[product_id] = allocation
            else:
                required = sum((entry.quantity for entry in entries), Decimal(0))
                selected_rolls[product_id] = choose_roll(rolls, required)
        for line in product_lines:
            if line.unit_factor is not None:
                continue
            historical_unit = (line.unit_snapshot or '').strip()
            current_unit = (line.product.get_measure_unit_display() or '').strip()
            if historical_unit.casefold() != current_unit.casefold():
                raise InventoryError(
                    f'Invoice line for {line.product.name} uses the historical unit '
                    f'{historical_unit or "(missing)"}, but its current inventory unit is '
                    f'{current_unit or "(missing)"}. Do not change the payment amount. '
                    'Reconcile the product unit and cost, then correct the invoice through '
                    'the approved financial workflow.'
                )
        # Recheck immediately before stock leaves: a newer receipt may have raised
        # weighted-average cost after this invoice was drafted or issued.
        from billing.services import BillingService
        BillingService._validate_product_cost_floors(
            organization=organization,
            actor=actor,
            line_items=product_lines,
            document_discount=getattr(invoice, 'discount_amount', Decimal('0.00')),
        )
        subtotal = sum((line.line_total for line in billing_lines), Decimal('0.00'))
        document_discount = money(getattr(invoice, 'discount_amount', Decimal('0.00')))
        processed_discount = Decimal('0.00')
        discount_shares = {}
        for index, entry in enumerate(billing_lines):
            share = (document_discount - processed_discount if index == len(billing_lines) - 1 else
                     money(document_discount * entry.line_total / subtotal) if subtotal else Decimal('0.00'))
            discount_shares[entry.pk] = share
            processed_discount += share

        for line in product_lines:
            product = line.product
            if product.tenant_id != organization.id:
                raise PermissionDenied('Cross-tenant invoice product denied.')
            allocated_discount = discount_shares[line.pk]
            net_revenue = money(line.line_total - allocated_discount)
            cost_total = Decimal('0.00')
            cable_roll = selected_rolls.get(product.pk)
            allocation = piece_allocations.get(product.pk)
            piece_sources = []

            if product.item_type == Product.ItemType.PHYSICAL and product.track_stock:
                locked_product, balance = cls._locked_product_and_balance(organization=organization, product_id=product.pk,
                    packaging_receipt=product.packaging_enabled)
                quantity = stock_quantity(line.base_quantity if line.unit_factor is not None else line.quantity)
                pairs = []
                stock_cost_floor = balance.average_cost
                if line.unit_factor is not None:
                    try:
                        pairs = validate_selection(organization=organization, line=line,
                            selections=selections_for(line), locked=locked_containers)
                    except ValidationError as exc:
                        raise InventoryError(str(exc)) from exc
                if quantity <= 0 or balance.quantity < quantity:
                    raise InventoryError(f'Insufficient stock for {product.name}. Available: {balance.quantity}.')
                if quantity != quantity.to_integral_value() and BoxOpeningRule.includes_product(product):
                    raise InventoryError('Sell linked box and meter SKUs in whole quantities.')
                if product.is_serialized:
                    if quantity != quantity.to_integral_value():
                        raise InventoryError(f'{product.name} must be sold in whole serialized units.')
                    selections = list(
                        DocumentSerialSelection.objects.unscoped()
                        .select_for_update()
                        .select_related('stock_unit')
                        .filter(tenant=organization, billing_line=line)
                    )
                    if len(selections) != int(quantity):
                        raise InventoryError(f'Select exactly {int(quantity)} available serial numbers for {product.name}.')
                    unit_ids = [selection.stock_unit_id for selection in selections]
                    units = list(
                        StockUnit.objects.unscoped()
                        .select_for_update()
                        .filter(pk__in=unit_ids, tenant=organization, product=product, status=StockUnit.Status.AVAILABLE)
                    )
                    if len(units) != len(unit_ids):
                        raise InventoryError(f'A selected serial number for {product.name} is no longer available.')
                    cost_total = money(sum((unit.unit_cost for unit in units), Decimal('0.00')))
                    now = timezone.now()
                    StockUnit.objects.unscoped().filter(pk__in=unit_ids).update(
                        status=StockUnit.Status.SOLD, sold_billing_line=line, sold_at=now
                    )
                    DocumentSerialSelection.objects.unscoped().filter(pk__in=[s.pk for s in selections]).update(sold_at=now)
                    movement_unit_cost = money(cost_total / quantity)
                else:
                    movement_unit_cost = balance.average_cost
                    if line.unit_factor is not None:
                        cost_total = money(balance.quantity * movement_unit_cost) - money(
                            (balance.quantity - quantity) * movement_unit_cost,
                        )
                    else:
                        if cable_roll:
                            exact_meter_cost = cable_roll.opening.transferred_cost / cable_roll.opening.meters
                            stock_cost_floor = max(stock_cost_floor, exact_meter_cost)
                            movement_unit_cost = cost(exact_meter_cost)
                            if allocation:
                                weighted_cost = Decimal(0)
                                for roll, length in allocation:
                                    rate = roll.opening.transferred_cost / roll.opening.meters
                                    stock_cost_floor = max(stock_cost_floor, rate)
                                    piece_cost = consume(roll, length)
                                    cost_total += piece_cost
                                    weighted_cost += rate * length
                                    piece_sources.append({
                                        'opening_id': roll.opening_id, 'roll_label': str(roll.label), 'meters': length,
                                        'cost': str(piece_cost),
                                    })
                                movement_unit_cost = cost(weighted_cost / quantity)
                            else:
                                cost_total = consume(cable_roll, quantity)
                        else:
                            cost_total = money(quantity * movement_unit_cost)

                # Compare the actual locked acquisition cost, including selected
                # serial costs. A stale pre-lock average cannot authorize a loss.
                # Raising here rolls back receipt/payment, serials and stock.
                if net_revenue / quantity <= stock_cost_floor or net_revenue < cost_total:
                    raise InventoryError(
                        f'The net selling amount for {product.name} does not meet the current stock cost requirements. '
                        'Ask an authorized manager to review pricing before payment.'
                    )

                balance.quantity = stock_quantity(balance.quantity - quantity)
                if cable_roll:
                    from .models import CableRoll
                    remaining_value = sum(CableRoll.objects.unscoped().filter(
                        tenant=organization, opening__rule__meter_product=product,
                    ).values_list('remaining_cost', flat=True), Decimal(0))
                    balance.average_cost = cost(remaining_value / balance.quantity) if balance.quantity else Decimal(0)
                balance.save(update_fields=['quantity', 'average_cost', 'updated_at'])
                cls._sync_legacy_stock(locked_product, balance)
                movement = StockMovement.objects.create(
                    organization=organization,
                    tenant=organization,
                    product=product,
                    movement_type=StockMovement.MovementType.SALE_OUT,
                    quantity=-quantity,
                    balance_after=balance.quantity,
                    unit_cost=movement_unit_cost,
                    billing_line=line,
                    created_by=actor,
                )
                if pairs:
                    post_allocations(organization=organization, line=line, movement=movement,
                        pairs=pairs, cost_total=cost_total, unit_cost=movement_unit_cost)

            InventorySaleLine.objects.create(
                sale=sale,
                billing_line=line,
                cable_roll=cable_roll,
                cable_piece_sources=piece_sources,
                cost_total=cost_total,
                net_revenue=net_revenue,
            )

        sale.stock_deducted = True
        sale.completed_at = timezone.now()
        sale.receipt = receipt
        sale.save(update_fields=['stock_deducted', 'completed_at', 'receipt'])
        audit(
            organization=organization,
            actor=actor,
            action='inventory.sale.completed',
            obj=sale,
            new_value={'invoice_id': invoice.pk, 'receipt_id': receipt.pk, 'stock_deducted': True},
        )
        return sale


class CartService:
    PACK_PRICE_REVIEW_MESSAGE = 'A pack sale price has changed. Update the cart prices and review the new total before continuing.'

    @staticmethod
    def _line_snapshot(line):
        if line is None:
            return {}
        return {'line_id': line.pk, 'product_id': line.product_id, 'quantity': str(line.quantity),
                'unit_price': str(line.unit_price), 'discount_amount': str(line.discount_amount),
                'serial_ids': list(line.serial_selections.values_list('stock_unit_id', flat=True))}

    @staticmethod
    def record_activity(*, cart, actor, kind, old_value=None, new_value=None, membership=None):
        audit(organization=cart.tenant, actor=actor, action='inventory.cart.updated', obj=cart,
              old_value=old_value, new_value=new_value,
              metadata={'kind': kind, 'cart_id': cart.pk, 'created_by_id': cart.created_by_id,
                        'actor_username': actor.get_username(),
                        'membership_id': membership.pk if membership else None, 'stock_changed': False})

    @classmethod
    @transaction.atomic
    def save_details(cls, *, organization, cart_id, data, actor, membership, require_reviewed_pack_prices=False):
        from .cart_lifecycle import visible_carts
        from .forms import CartForm
        cart = visible_carts(organization=organization, actor=actor, membership=membership).select_for_update().filter(
            pk=cart_id, status=Cart.Status.DRAFT,
        ).first()
        if cart is None:
            raise PermissionDenied('Draft cart unavailable.')
        form = CartForm(data, instance=cart, organization=organization, membership=membership)
        old = {field: str(getattr(cart, field)) for field in form.Meta.fields}
        if not form.is_valid():
            raise ValidationError(dict(form.errors))
        changed = form.has_changed()
        old_prices = list(cart.lines.values('id', 'unit_price'))
        cart = form.save()
        cls.refresh_cart_prices(cart=cart, require_reviewed_pack_prices=require_reviewed_pack_prices)
        from billing.services import BillingService
        BillingService.compute_totals(tax_rate=cart.tax_rate, line_items=list(cart.lines.select_related('product')),
                                      discount_amount=cart.discount_amount)
        cls.validate_discount_authority(cart=cart, actor=actor, membership=membership)
        new_prices = list(cart.lines.values('id', 'unit_price'))
        if changed or old_prices != new_prices:
            cls.record_activity(cart=cart, actor=actor, kind='details', membership=membership,
                                old_value={'fields': old, 'prices': [{k:str(v) for k,v in p.items()} for p in old_prices]},
                                new_value={'fields': {field: str(getattr(cart, field)) for field in form.Meta.fields},
                                           'prices': [{k:str(v) for k,v in p.items()} for p in new_prices]})
        return cart

    @classmethod
    @transaction.atomic
    def remove_line(cls, *, organization, cart_id, line_id, actor, membership=None):
        from .cart_lifecycle import visible_carts
        cart = visible_carts(organization=organization, actor=actor, membership=membership).select_for_update().filter(
            pk=cart_id, status=Cart.Status.DRAFT,
        ).first()
        if cart is None:
            raise PermissionDenied('Draft cart unavailable.')
        line = CartLine.objects.select_for_update().select_related('product').filter(
            tenant=organization, cart=cart, pk=line_id,
        ).first()
        if line is None:
            raise PermissionDenied('Cart item unavailable.')
        old = {'cart_id': cart.pk, 'product_id': line.product_id, 'product_name': line.product.name,
               'quantity': str(line.quantity), 'unit_price': str(line.unit_price),
               'discount_amount': str(line.discount_amount),
               'serial_unit_ids': list(line.serial_selections.order_by('stock_unit_id').values_list('stock_unit_id', flat=True))}
        audit(organization=organization, actor=actor, action='inventory.cart_line.removed', obj=line,
              old_value=old, metadata={'cart_status': cart.status, 'serialized': line.product.is_serialized,
                                       'stock_changed': False, 'cart_id': cart.pk})
        line.delete()
        cls.record_activity(cart=cart, actor=actor, kind='line_removed', old_value=old, membership=membership)
        return cart

    @classmethod
    @transaction.atomic
    def adjust_line(cls, *, organization, cart_id, product_id, direction, actor, membership=None, line_id=None,
                    quantity=None):
        from .cart_lifecycle import visible_carts
        from .packaging_sales import CART_ITEM_UNAVAILABLE, cart_line_uses_packaging, cart_packaging_enabled
        from django.http import QueryDict
        from products.pricing import BelowCostError, validate_net_unit_price
        if direction not in {'add', 'increase', 'decrease', 'set'}:
            raise InventoryError('Unsupported quantity action.')
        if direction == 'set':
            if line_id is None:
                raise InventoryError('Choose an existing cart item.')
            quantity = CartLine._meta.get_field('quantity').formfield(min_value=Decimal('0.01')).clean(quantity)
        cart = visible_carts(organization=organization, actor=actor, membership=membership).select_for_update().filter(
            pk=cart_id, status=Cart.Status.DRAFT,
        ).first()
        if cart is None:
            raise PermissionDenied('Draft cart unavailable.')
        product = Product.objects.select_for_update().filter(tenant=organization, pk=product_id, is_active=True).first()
        if product is None or product.is_serialized:
            raise InventoryError('Choose an available non-serialized product.')
        packaging_enabled = cart_packaging_enabled()
        if product.packaging_enabled:
            if not packaging_enabled:
                raise InventoryError(CART_ITEM_UNAVAILABLE)
            from .packaging_sales import validate_sale_line, suggest
            line = cart.lines.select_for_update().filter(tenant=organization, product=product, pk=line_id).first() if line_id else None
            if line is None:
                raise InventoryError('Choose a selling unit and review physical pieces before adding this product.')
            validate_sale_line(organization=organization, line=line)
            if direction != 'set':
                quantity = line.quantity + (1 if direction in {'add', 'increase'} else -1)
            if quantity <= 0:
                return cls.remove_line(organization=organization, cart_id=cart.pk, line_id=line.pk, actor=actor, membership=membership)
            line.quantity = quantity
            line.base_quantity = quantity * line.unit_factor
            used = {}
            for other in cart.lines.filter(product=product).exclude(pk=line.pk):
                for pk, amount in other.container_selections.values_list('container_id', 'base_quantity'):
                    used[pk] = used.get(pk, Decimal('0')) + amount
            data = QueryDict('', mutable=True)
            data.update(product=str(product.pk), quantity=str(quantity), discount_amount=str(line.discount_amount),
                        sale_packaging=str(line.packaging_id or ''), sale_configuration=str(line.packaging_version))
            for pk, amount in suggest(organization=organization, line=line, used=used):
                data[f'container_{pk}'] = format(amount.normalize(), 'f')
            cls.save_line(organization=organization, cart_id=cart.pk, line_id=line.pk, data=data, actor=actor, membership=membership)
            return cart
        if direction == 'set':
            line = cart.lines.select_for_update().filter(tenant=organization, product=product, pk=line_id).first()
            if line is None:
                raise InventoryError('This item is unavailable in the draft sale.')
            if line.cable_pieces:
                raise InventoryError('Edit the item to change the cable piece lengths.')
            data = QueryDict('', mutable=True)
            data.update(product=str(product.pk), quantity=str(quantity), discount_amount=str(line.discount_amount))
            cls.save_line(organization=organization, cart_id=cart.pk, line_id=line.pk, data=data,
                          actor=actor, membership=membership)
            return cart
        line = cart.lines.select_for_update().filter(tenant=organization, product=product).first()
        if line and not packaging_enabled and cart_line_uses_packaging(line):
            raise InventoryError(CART_ITEM_UNAVAILABLE)
        if line and line.cable_pieces:
            raise InventoryError('Edit the item to change the cable piece lengths.')
        if direction == 'decrease':
            if line is None:
                return cart
            if line.quantity <= 1:
                return cls.remove_line(organization=organization, cart_id=cart.pk, line_id=line.pk,
                                       actor=actor, membership=membership)
            old = {'line_id': line.pk, 'quantity': str(line.quantity), 'unit_price': str(line.unit_price)}
            line.quantity -= 1
            line.unit_price, _ = cls.line_pricing(product=product, quantity=line.quantity, customer=cart.customer,
                                                sale_pricing_category=cart.sale_pricing_category)
            try:
                validate_net_unit_price(product=product, quantity=line.quantity, unit_price=line.unit_price,
                                       line_discount=line.discount_amount, actor=actor, organization=organization)
            except BelowCostError as exc:
                raise InventoryError(str(exc)) from exc
            line.save(update_fields=['quantity', 'unit_price', 'updated_at'])
            cls.validate_discount_authority(cart=cart, actor=actor, membership=membership)
            cls.record_activity(cart=cart, actor=actor, kind='quantity', old_value=old,
                                new_value={'line_id': line.pk, 'quantity': str(line.quantity), 'unit_price': str(line.unit_price)},
                                membership=membership)
        else:
            data = QueryDict('', mutable=True)
            data.update({'product': str(product_id), 'quantity': '1', 'discount_amount': '0'})
            cls.save_line(organization=organization, cart_id=cart.pk, data=data, actor=actor, membership=membership)
        return cart

    @classmethod
    @transaction.atomic
    def save_line(cls, *, organization, cart_id, data, actor, membership=None, line_id=None):
        """Add quantities/serials to one product line; edits replace its values."""
        from .cart_lifecycle import visible_carts
        from .forms import CartLineForm
        from .packaging_sales import CART_ITEM_UNAVAILABLE, cart_packaging_enabled
        from users.permissions import PermissionCode, has_tenant_permission

        if not has_tenant_permission(actor, organization, PermissionCode.CART_MANAGE, membership=membership):
            raise PermissionDenied('Cannot manage cart items.')
        cart = visible_carts(organization=organization, actor=actor, membership=membership).select_for_update().filter(
            pk=cart_id, status=Cart.Status.DRAFT,
        ).first()
        if cart is None:
            raise PermissionDenied('Draft cart unavailable.')
        line = cart.lines.filter(tenant=organization, pk=line_id).first() if line_id else None
        if line_id and line is None:
            raise PermissionDenied('Cart item unavailable.')
        old = cls._line_snapshot(line)
        incoming = CartLineForm(data, instance=line, organization=organization, cart=cart,
                                sale_pricing_category=cart.sale_pricing_category, membership=membership)
        if not incoming.is_valid():
            raise ValidationError(dict(incoming.errors))
        data = incoming.data
        product = incoming.cleaned_data['product']
        if not cart_packaging_enabled():
            # Packaging activation locks this same row before checking for drafts.
            locked_product = Product.objects.select_for_update(no_key=True).filter(
                tenant=organization, pk=product.pk, is_active=True,
            ).first()
            if locked_product is None or locked_product.packaging_enabled:
                raise InventoryError(CART_ITEM_UNAVAILABLE)
        if not line_id:
            line = cart.lines.filter(tenant=organization, product=product, packaging_id=incoming.instance.packaging_id).first()
            old = cls._line_snapshot(line)
        if line and not line_id:
            if line.cable_pieces or incoming.cleaned_data.get('cable_pieces'):
                raise InventoryError('Edit the existing item to set the cable piece lengths.')
            selected = list(incoming.cleaned_data['serial_units'])
            saved_ids = list(line.serial_selections.values_list('stock_unit_id', flat=True))
            if set(saved_ids).intersection(unit.pk for unit in selected):
                raise ValidationError({'serial_units': 'A selected serial is already in this cart. Choose a different serial or edit the existing item.'})
            merged = data.copy()
            merged['quantity'] = str(line.quantity + incoming.cleaned_data['quantity'])
            if product.packaging_enabled:
                for container_id, amount in line.container_selections.values_list('container_id', 'base_quantity'):
                    name = f'container_{container_id}'
                    # Stored allocations have six decimal places. The cart
                    # form expects whole-unit input without that storage scale.
                    total = Decimal(merged.get(name) or '0') + amount
                    merged[name] = format(total.normalize(), 'f')
            merged['discount_amount'] = str(line.discount_amount + incoming.cleaned_data['discount_amount'])
            merged.setlist('serial_units', [str(pk) for pk in saved_ids] + [str(unit.pk) for unit in selected])
            incoming = CartLineForm(merged, instance=line, organization=organization, cart=cart,
                                    sale_pricing_category=cart.sale_pricing_category, membership=membership)
            if not incoming.is_valid():
                raise ValidationError(dict(incoming.errors))
        obj = incoming.save(commit=False)
        obj.cart = cart
        obj.unit_price, _ = cls.line_pricing(product=product, quantity=obj.quantity, customer=cart.customer,
                                            sale_pricing_category=cart.sale_pricing_category,
                                            packaging=obj.packaging, aggregate_base_quantity=incoming.aggregate_base_quantity)
        obj.save()
        if obj.unit_factor is not None:
            from .packaging_sales import replace_selections
            replace_selections(organization=organization, line=obj, selections=incoming.selected_containers)
        cls.refresh_cart_prices(cart=cart)
        obj.serial_selections.all().delete()
        CartSerialSelection.objects.bulk_create([
            CartSerialSelection(tenant=organization, cart_line=obj, stock_unit=unit)
            for unit in incoming.cleaned_data['serial_units']
        ])
        cls.validate_discount_authority(cart=cart, actor=actor, membership=membership)
        audit(organization=organization, actor=actor, action='inventory.cart_line.saved', obj=obj,
              new_value={'quantity': str(obj.quantity), 'serial_ids': list(obj.serial_selections.values_list('stock_unit_id', flat=True))},
              metadata={'stock_changed': False, 'cart_id': cart.pk})
        cls.record_activity(cart=cart, actor=actor, kind='line_saved', old_value=old,
                            new_value={'line_id': obj.pk, 'product_id': obj.product_id, 'quantity': str(obj.quantity),
                                       'unit_price': str(obj.unit_price), 'discount_amount': str(obj.discount_amount),
                                       'serial_ids': list(obj.serial_selections.values_list('stock_unit_id', flat=True))},
                            membership=membership)
        return obj

    @classmethod
    @transaction.atomic
    def start(cls, *, organization, actor, membership=None):
        from django.contrib.auth import get_user_model
        from .cart_lifecycle import genuinely_empty, visible_carts
        from users.permissions import PermissionCode, has_tenant_permission
        if not has_tenant_permission(actor, organization, PermissionCode.SALES_DOCUMENTS_CREATE, membership=membership):
            raise PermissionDenied('Cannot start a sale.')
        # A stable row exists even when there are no carts yet. Locking only an
        # empty queryset cannot serialize simultaneous first requests.
        # NO KEY UPDATE allows concurrent foreign-key references to the actor
        # (for example checkout), while still serializing Start sale requests.
        get_user_model().objects.select_for_update(no_key=True).get(pk=actor.pk)
        candidates = visible_carts(organization=organization, actor=actor, membership=membership).select_for_update(of=('self',)).filter(
            created_by=actor, status=Cart.Status.DRAFT,
            updated_at__gt=timezone.now() - timedelta(hours=24),
            customer__isnull=True, quotation__isnull=True, invoice__isnull=True,
            lines__isnull=True,
        ).order_by('-updated_at', '-pk')
        for cart in candidates:
            if genuinely_empty(cart):
                return cart
        cart = Cart.objects.create(organization=organization, tenant=organization, created_by=actor)
        audit(organization=organization, actor=actor, action='inventory.cart.created', obj=cart)
        return cart

    @classmethod
    @transaction.atomic
    def restore(cls, *, organization, cart_id, actor, membership=None):
        from .cart_lifecycle import business_linked, visible_carts
        from users.permissions import PermissionCode, has_tenant_permission
        if not has_tenant_permission(actor, organization, PermissionCode.FINANCE_SALES_VIEW_ALL, membership=membership):
            raise PermissionDenied('Only authorized sales managers can restore carts.')
        cart = visible_carts(organization=organization, actor=actor, membership=membership).select_for_update().filter(pk=cart_id).first()
        if cart is None:
            raise PermissionDenied('Cart unavailable.')
        if cart.status != Cart.Status.ABANDONED or business_linked(cart) or cart.converted_at:
            raise InventoryError('Only abandoned carts without business links can be restored.')
        cart.status = Cart.Status.DRAFT
        cart.restored_at = timezone.now()
        cart.restored_by = actor
        cart.save(update_fields=['status', 'restored_at', 'restored_by', 'updated_at'])
        audit(organization=organization, actor=actor, action='inventory.cart.restored', obj=cart,
              old_value={'status': Cart.Status.ABANDONED}, new_value={'status': cart.status},
              metadata={'stock_changed': False})
        return cart

    @classmethod
    def validate_restored(cls, *, cart):
        if not cart.restored_at:
            return
        for line in cart.lines.select_related('product', 'product__inventory_balance').prefetch_related('serial_selections__stock_unit'):
            product = line.product
            if not product.is_active or product.tenant_id != cart.tenant_id:
                raise InventoryError(f'Item #{line.pk} is unavailable. Remove or replace it before conversion.')
            if line.unit_factor is not None:
                from .packaging_sales import validate_sale_line
                validate_sale_line(organization=cart.tenant, line=line)
            price, _ = cls.line_pricing(product=product, quantity=line.quantity, customer=cart.customer,
                                       sale_pricing_category=cart.sale_pricing_category, packaging=line.packaging,
                                       aggregate_base_quantity=sum((other.base_quantity or other.quantity for other in cart.lines.filter(product=product)), Decimal('0')) if product.packaging_enabled else None)
            if money(line.unit_price) != price:
                raise InventoryError(f'Pricing for {product.name} has changed. Edit and review the item before conversion.')
            if product.track_stock and product.item_type == Product.ItemType.PHYSICAL and (line.base_quantity or line.quantity) > product.available_stock:
                raise InventoryError(f'Availability for {product.name} has changed. Review its quantity before conversion.')
            if product.is_serialized and any(selection.stock_unit.status != StockUnit.Status.AVAILABLE for selection in line.serial_selections.all()):
                raise InventoryError(f'Serial availability for {product.name} has changed. Review serial selections before conversion.')

    @classmethod
    def set_line_discount(cls, *, organization, cart_id, line_id, discount_amount, actor, membership=None):
        """Apply one draft-line discount under the same checkout and grant rules."""
        from products.pricing import BelowCostError, validate_net_unit_price
        from users.permissions import PermissionCode, has_tenant_permission

        if not has_tenant_permission(actor, organization, PermissionCode.CART_DISCOUNT_APPLY, membership=membership):
            raise InventoryError('You do not have permission to apply discounts.')
        with transaction.atomic():
            cart = Cart.objects.select_for_update().filter(
                tenant=organization, pk=cart_id, status=Cart.Status.DRAFT,
            ).first()
            if cart is None:
                raise InventoryError('This draft sale is unavailable.')
            from .cart_lifecycle import visible_carts
            if not visible_carts(organization=organization, actor=actor, membership=membership).filter(pk=cart.pk).exists():
                raise PermissionDenied('Cart unavailable.')
            line = CartLine.objects.select_for_update().select_related('product').filter(
                tenant=organization, cart=cart, pk=line_id,
            ).first()
            if line is None:
                raise InventoryError('This item is unavailable in the draft sale.')
            previous_prices = [{k:str(v) for k,v in p.items()} for p in cart.lines.values('id', 'unit_price')]
            cls.refresh_cart_prices(cart=cart)
            line.refresh_from_db()
            previous_discount = line.discount_amount
            amount = money(discount_amount)
            if amount < 0 or amount > line.quantity * line.unit_price:
                raise InventoryError('Item discount cannot exceed the line amount.')
            line.discount_amount = amount
            line.save(update_fields=['discount_amount', 'updated_at'])
            cls.validate_discount_authority(cart=cart, actor=actor, membership=membership)
            lines = list(cart.lines.select_related('product').order_by('id'))
            subtotal = sum((item.line_total for item in lines), Decimal('0.00'))
            if cart.discount_amount > subtotal:
                raise InventoryError('Cart discount cannot exceed the subtotal after item discounts.')
            allocated = Decimal('0.00')
            for index, item in enumerate(lines):
                if index == len(lines) - 1:
                    share = cart.discount_amount - allocated
                else:
                    share = cart.discount_amount * item.line_total / subtotal if subtotal else Decimal('0.00')
                    allocated += share
                try:
                    validate_net_unit_price(
                        product=item.product, quantity=item.quantity, unit_price=item.unit_price,
                        line_discount=item.discount_amount, allocated_document_discount=share, base_quantity=item.base_quantity,
                        actor=actor, organization=organization,
                    )
                except BelowCostError as exc:
                    raise InventoryError(str(exc)) from exc
            current_prices = [{k:str(v) for k,v in p.items()} for p in cart.lines.values('id', 'unit_price')]
            if previous_discount != amount or previous_prices != current_prices:
                cls.record_activity(cart=cart, actor=actor, kind='line_discount', membership=membership,
                                    old_value={'line_id': line.pk, 'discount_amount': str(previous_discount), 'prices': previous_prices},
                                    new_value={'line_id': line.pk, 'discount_amount': str(amount), 'prices': current_prices})
            return cart

    @classmethod
    def validate_discount_authority(cls, *, cart, actor, membership=None):
        """Enforce the actor's current cap over all line and cart discounts."""
        from users.permissions import discount_authorization_error, membership_for

        membership = membership or membership_for(actor, cart.tenant)
        lines = list(cart.lines.all())
        gross_subtotal = sum((line.quantity * line.unit_price for line in lines), Decimal('0.00'))
        total_discount = cart.discount_amount + sum(
            (line.discount_amount for line in lines), Decimal('0.00')
        )
        error = discount_authorization_error(
            membership,
            gross_subtotal=gross_subtotal,
            total_discount=total_discount,
        )
        if error:
            raise InventoryError(error)

    WHOLESALE_TIERS = {
        Customer.PricingTier.WHOLESALE,
    }

    @classmethod
    def line_pricing(
        cls, *, product: Product, quantity: Decimal, customer: Customer | None = None,
        sale_pricing_category: str = Cart.SalePricingCategory.LEGACY_RETAIL,
        packaging=None, aggregate_base_quantity=None,
    ):
        """Return the POS price and the tier actually applied."""
        from products.pricing import catalog_sale_price, resolve_sale_category

        tier_quantity = aggregate_base_quantity if aggregate_base_quantity is not None else quantity
        category = resolve_sale_category(product=product, category=sale_pricing_category, customer=customer)
        if category == Cart.SalePricingCategory.LEGACY_RETAIL:
            # Preserve the quantity break on older carts for ordinary items.
            if product.allow_wholesale and product.wholesale_price is not None and tier_quantity >= product.wholesale_min_quantity:
                category = Product.PricingMode.WHOLESALE
        price, mode = catalog_sale_price(product=product, category=category, quantity=tier_quantity,
                                         packaging=packaging, package_quantity=quantity)
        return money(price), mode

    @classmethod
    def quoted_line_prices(cls, *, cart, lines):
        base_totals = {}
        for line in lines:
            base_totals[line.product_id] = base_totals.get(line.product_id, Decimal('0')) + (line.base_quantity or line.quantity)
        return {
            line.pk: cls.line_pricing(
                product=line.product, quantity=line.quantity, customer=cart.customer,
                sale_pricing_category=cart.sale_pricing_category, packaging=line.packaging,
                aggregate_base_quantity=base_totals[line.product_id] if line.product.packaging_enabled else None,
            )
            for line in lines
        }

    @classmethod
    def refresh_cart_prices(cls, *, cart: Cart, require_reviewed_pack_prices=False):
        """Keep the draft preview aligned with the price that checkout will issue."""
        from .packaging_sales import CART_REMOVE_UNAVAILABLE_ITEMS, cart_line_uses_packaging, cart_packaging_enabled

        lines = list(cart.lines.select_related('product', 'packaging'))
        if not cart_packaging_enabled() and any(cart_line_uses_packaging(line) for line in lines):
            raise InventoryError(CART_REMOVE_UNAVAILABLE_ITEMS)
        prices = cls.quoted_line_prices(cart=cart, lines=lines)
        for line in lines:
            if line.unit_factor is not None:
                from .packaging_sales import validate_sale_line
                validate_sale_line(organization=cart.tenant, line=line)
            unit_price, _ = prices[line.pk]
            if money(line.unit_price) != unit_price:
                if require_reviewed_pack_prices and line.product.packaging_enabled:
                    raise InventoryError(cls.PACK_PRICE_REVIEW_MESSAGE)
                line.unit_price = unit_price
                line.save(update_fields=['unit_price', 'updated_at'])
        from billing.services import BillingService
        BillingService._validate_product_cost_floors(organization=cart.tenant, actor=None,
            line_items=lines, document_discount=cart.discount_amount)

    @classmethod
    @transaction.atomic
    def update_draft_prices(cls, *, organization, cart_id, actor, membership):
        from .cart_lifecycle import business_linked, visible_carts

        cart = visible_carts(organization=organization, actor=actor, membership=membership).select_for_update().filter(
            pk=cart_id, status=Cart.Status.DRAFT,
        ).first()
        if cart is None:
            raise PermissionDenied('Draft cart unavailable.')
        if business_linked(cart) or cart.converted_at:
            raise InventoryError('This draft has unexpected business links. Ask a manager to review it.')

        def prices():
            return {str(pk): str(price) for pk, price in cart.lines.values_list('pk', 'unit_price')}

        before = prices()
        cls.refresh_cart_prices(cart=cart)
        cls.validate_discount_authority(cart=cart, actor=actor, membership=membership)
        after = prices()
        if before != after:
            cls.record_activity(cart=cart, actor=actor, membership=membership, kind='prices_updated',
                                old_value={'prices': before}, new_value={'prices': after})

    @classmethod
    @transaction.atomic
    def abandon(cls, *, organization, cart_id: int, actor, reason="", membership=None) -> tuple[Cart, bool]:
        """Soft-discard an editable sale without mutating stock or financial records."""
        cart = Cart.objects.unscoped().select_for_update().filter(pk=cart_id).first()
        if cart is None:
            raise InventoryError('Sale not found.')
        if cart.tenant_id != organization.id:
            raise PermissionDenied('Cross-tenant cart access denied.')
        from .cart_lifecycle import visible_carts, business_linked
        if not visible_carts(organization=organization, actor=actor, membership=membership).filter(pk=cart.pk).exists():
            raise PermissionDenied('Cart unavailable.')
        if cart.status == Cart.Status.ABANDONED:
            return cart, False
        if cart.status != Cart.Status.DRAFT or business_linked(cart) or cart.converted_at:
            raise InventoryError('Only an unconverted draft sale can be discarded.')

        line_count = cart.lines.count()
        subtotal = money(cart.subtotal)
        old_value = {'status': cart.status, 'line_count': line_count, 'subtotal': str(subtotal)}
        from .models import ProvisionalContainerAllocation
        ProvisionalContainerAllocation.objects.unscoped().filter(tenant=organization, cart_line__cart=cart).delete()
        cart.status = Cart.Status.ABANDONED
        cart.abandoned_at = timezone.now()
        cart.abandoned_by = actor
        cart.abandonment_reason = reason.strip()[:500]
        cart.save(update_fields=['status', 'abandoned_at', 'abandoned_by', 'abandonment_reason'])
        audit(
            organization=organization,
            actor=actor,
            action='inventory.cart.abandoned',
            obj=cart,
            old_value=old_value,
            new_value={'status': cart.status, 'line_count': line_count, 'subtotal': str(subtotal),
                       'reason': cart.abandonment_reason, 'abandoned_at': cart.abandoned_at.isoformat()},
            metadata={'stock_changed': False, 'financial_document_created': False},
        )
        return cart, True

    @classmethod
    def _walk_in_customer(cls, *, organization, label=''):
        settings_obj, _ = InventorySettings.objects.unscoped().get_or_create(
            tenant=organization,
            defaults={'organization': organization, 'walk_in_customer_label': 'Walk-in Customer'},
        )
        # Billing requires a customer FK. This internal, tenant-owned account
        # is never the identity of a shopper; every sale owns its own snapshot.
        customer, _ = Customer.all_objects.get_or_create(
            tenant=organization, is_pos_placeholder=True,
            defaults=dict(
                organization=organization,
                name=settings_obj.walk_in_customer_label.strip() or 'Walk-in Customer',
                customer_type='random',
                status=Customer.Status.ACTIVE,
                location='Walk-in',
            ),
        )
        return customer

    @classmethod
    @transaction.atomic
    def convert(cls, *, organization, cart_id: int, target: str, actor, membership=None):
        from billing.services import BillingService, LineItemInput
        from .packaging_sales import CART_REMOVE_UNAVAILABLE_ITEMS, cart_line_uses_packaging, cart_packaging_enabled

        cart = Cart.objects.unscoped().select_for_update().filter(pk=cart_id, tenant=organization).first()
        if cart is None:
            raise PermissionDenied('Cart is not available in the active tenant.')
        from users.permissions import PermissionCode, has_tenant_permission
        # This domain service retains its existing trusted-caller contract; HTTP
        # callers require canonical permissions before entering the service.
        if cart.created_by_id != actor.pk and not has_tenant_permission(actor, organization, PermissionCode.FINANCE_SALES_VIEW_ALL, membership=membership):
            raise PermissionDenied('Cart unavailable.')
        if cart.status != Cart.Status.DRAFT:
            if target == BillingDocument.DocumentType.INVOICE and cart.invoice_id:
                return cart.invoice
            if target == BillingDocument.DocumentType.QUOTATION and cart.quotation_id:
                return cart.quotation
            raise InventoryError('Only draft carts can be converted.')
        from .cart_lifecycle import business_linked
        if business_linked(cart) or cart.converted_at:
            raise InventoryError('This draft has unexpected business links. Ask a manager to review it.')
        if target not in {BillingDocument.DocumentType.QUOTATION, BillingDocument.DocumentType.INVOICE}:
            raise InventoryError('Cart can only become a quotation or invoice.')
        if cart.customer_id and cart.shipping_address.strip():
            raise InventoryError('A walk-in shipping address cannot be used with a registered customer.')
        lines = list(cart.lines.select_related('product', 'packaging').prefetch_related('serial_selections__stock_unit').order_by('id'))
        if not lines:
            raise InventoryError('Add at least one cart item before conversion.')
        if not cart_packaging_enabled() and any(cart_line_uses_packaging(line) for line in lines):
            raise InventoryError(CART_REMOVE_UNAVAILABLE_ITEMS)
        cls.validate_restored(cart=cart)
        customer = cart.customer or cls._walk_in_customer(organization=organization, label=cart.walk_in_name)
        prices = cls.quoted_line_prices(cart=cart, lines=lines)
        inputs = []
        for line in lines:
            if line.product.tenant_id != organization.id or not line.product.is_active:
                raise InventoryError('A cart product is unavailable.')
            fixed_price, pricing_mode = prices[line.pk]
            if money(line.unit_price) != fixed_price:
                if line.product.packaging_enabled:
                    raise InventoryError(cls.PACK_PRICE_REVIEW_MESSAGE)
                line.unit_price = fixed_price
                line.save(update_fields=['unit_price', 'updated_at'])
            if line.discount_amount < 0 or line.discount_amount > line.quantity * fixed_price:
                raise InventoryError('Item discount cannot exceed the line amount.')
            if line.product.is_serialized:
                selections = list(line.serial_selections.all())
                if len(selections) != int(line.quantity):
                    raise InventoryError(f'Select exactly {int(line.quantity)} serial numbers for {line.product.name}.')
            inputs.append(
                LineItemInput(
                    product_id=line.product_id,
                    description=line.product.name,
                    quantity=line.quantity,
                    cable_pieces=line.cable_pieces,
                    unit_price=fixed_price,
                    discount_amount=line.discount_amount,
                    pricing_mode=pricing_mode,
                    product_packaging_id=line.packaging_id,
                    packaging_version=line.packaging_version,
                    container_selections=tuple(line.container_selections.values_list('container_id', 'base_quantity')),
                )
            )
        # This execution-time gate catches stale drafts, revoked/reduced grants,
        # and any write path that did not pass through the browser forms.
        cls.validate_discount_authority(cart=cart, actor=actor, membership=membership)
        document = BillingService.create_document(
            organization=organization,
            created_by=actor,
            document_type=target,
            customer_id=customer.pk,
            issue_date=date.today(),
            status=(BillingDocument.Status.ISSUED if target == BillingDocument.DocumentType.INVOICE else BillingDocument.Status.DRAFT),
            currency='TZS',
            tax_rate=cart.tax_rate,
            discount_amount=cart.discount_amount,
            notes=cart.notes,
            items=inputs,
            sale_pricing_category=cart.sale_pricing_category,
            walk_in_name=(cart.walk_in_name.strip() or 'Walk-in Customer') if cart.customer_id is None else None,
            shipping_address=cart.shipping_address if cart.customer_id is None else '',
        )
        document_lines = list(document.items.order_by('id'))
        for cart_line, document_line in zip(lines, document_lines):
            if cart_line.product.packaging_enabled and document_line.unit_price != cart_line.unit_price:
                raise InventoryError(cls.PACK_PRICE_REVIEW_MESSAGE)
            for selection in cart_line.serial_selections.all():
                DocumentSerialSelection.objects.create(
                    organization=organization,
                    tenant=organization,
                    billing_line=document_line,
                    stock_unit=selection.stock_unit,
                )
        cart.status = Cart.Status.CONVERTED
        cart.converted_at = timezone.now()
        if target == BillingDocument.DocumentType.QUOTATION:
            cart.quotation = document
            update_fields = ['status', 'converted_at', 'quotation', 'updated_at']
        else:
            cart.invoice = document
            update_fields = ['status', 'converted_at', 'invoice', 'updated_at']
            InventoryService.ensure_invoice_sale(organization=organization, invoice=document, cart=cart)
        cart.save(update_fields=update_fields)
        audit(
            organization=organization,
            actor=actor,
            action=f'inventory.cart.converted_to_{target}',
            obj=cart,
            new_value={'document_id': document.pk, 'document_type': target},
        )
        return document

    @classmethod
    @transaction.atomic
    def checkout(cls, *, organization, cart_id, actor, payment_method, cash_received=None, payment_reference='', membership=None):
        """Complete a full cart payment once, including reference-free retries."""
        from billing.services import BillingService
        from users.permissions import PermissionCode, has_tenant_permission, can_view_sales_document
        from .packaging_sales import cart_line_uses_packaging, cart_packaging_enabled

        for permission in (PermissionCode.CART_MANAGE, PermissionCode.PAYMENT_REGISTER):
            if not has_tenant_permission(actor, organization, permission, membership=membership):
                raise PermissionDenied('You cannot complete this sale.')
        cart = Cart.objects.unscoped().select_for_update().filter(tenant=organization, pk=cart_id).first()
        if cart is None:
            raise PermissionDenied('Cart unavailable.')
        if cart.created_by_id != actor.pk and not has_tenant_permission(
            actor, organization, PermissionCode.FINANCE_SALES_VIEW_ALL, membership=membership,
        ):
            raise PermissionDenied('Cart unavailable.')
        if cart.invoice_id:
            if not can_view_sales_document(actor, cart.invoice, membership=membership):
                raise PermissionDenied('Invoice unavailable.')
            receipt = BillingDocument.objects.unscoped().filter(
                tenant=organization, invoice_id=cart.invoice_id,
                document_type=BillingDocument.DocumentType.RECEIPT,
            ).first()
            if receipt is not None:
                if cart.invoice.status != BillingDocument.Status.PAID:
                    raise InventoryError('This invoice needs review in billing before payment.')
                return receipt
            if not cart_packaging_enabled() and any(
                cart_line_uses_packaging(line) for line in cart.lines.select_related('product')
            ):
                raise InventoryError('Open the existing invoice in Billing to review payment.')
        if payment_method not in {'cash', 'bank', 'mobile_money', 'card', 'other'}:
            raise InventoryError('Select a valid payment method.')
        if len(payment_reference) > 80:
            raise InventoryError('Payment reference cannot exceed 80 characters.')
        invoice = cls.convert(
            organization=organization, cart_id=cart_id, target=BillingDocument.DocumentType.INVOICE,
            actor=actor, membership=membership,
        )
        if payment_method == 'cash':
            if cash_received is None:
                raise InventoryError('Enter the amount of cash received.')
            try:
                tendered = Decimal(str(cash_received))
                normalized_tendered = money(tendered)
            except (ArithmeticError, TypeError, ValueError):
                raise InventoryError('Enter a valid cash amount.') from None
            if tendered != normalized_tendered or normalized_tendered <= Decimal('0.00'):
                raise InventoryError('Cash received must be a positive amount with no more than two decimal places.')
            if normalized_tendered < invoice.total:
                raise InventoryError(
                    f'Cash received is below the sale total ({invoice.total:,.2f} TZS).'
                )
        return BillingService.create_receipt_from_invoice(
            organization=organization, created_by=actor, invoice_id=invoice.pk,
            amount_paid=invoice.total, payment_date=timezone.localdate(),
            payment_method=payment_method, payment_reference=payment_reference,
            cash_received=tendered if payment_method == 'cash' else None,
        )

    @classmethod
    def copy_document_serials(cls, *, organization, source: BillingDocument, target: BillingDocument):
        source_lines = list(source.items.order_by('id'))
        target_lines = list(target.items.order_by('id'))
        for source_line, target_line in zip(source_lines, target_lines):
            for selection in DocumentSerialSelection.objects.unscoped().filter(tenant=organization, billing_line=source_line):
                DocumentSerialSelection.objects.get_or_create(
                    organization=organization,
                    tenant=organization,
                    billing_line=target_line,
                    stock_unit=selection.stock_unit,
                )

    @classmethod
    def copy_quotation_context(cls, *, organization, quotation: BillingDocument, invoice: BillingDocument):
        cart = Cart.objects.unscoped().filter(tenant=organization, quotation=quotation).first()
        cls.copy_document_serials(organization=organization, source=quotation, target=invoice)
        if cart:
            Cart.objects.unscoped().filter(pk=cart.pk).update(invoice=invoice)
        InventoryService.ensure_invoice_sale(organization=organization, invoice=invoice, cart=cart)
