"""Continuous cable stock. Call mutation helpers only under the product row lock."""
from decimal import Decimal
from django.db.models import Max, Sum
from .models import CableRoll
from .services import InventoryError, money


def authorize_sale(*, organization, actor, support_session=None):
    from django.core.exceptions import PermissionDenied
    from products.packaging import authorize as authorize_support
    from users.models import TenantMembership
    from users.permissions import PermissionCode, has_tenant_permission, membership_for

    if not actor or not actor.is_authenticated or not actor.is_active or not organization.is_active:
        raise PermissionDenied('An active tenant membership is required.')
    membership = membership_for(actor, organization)
    if support_session is not None or (membership and membership.base_role == TenantMembership.BaseRole.SUPER_ADMIN):
        membership = authorize_support(organization=organization, actor=actor, support_session=support_session)
    if not has_tenant_permission(actor, organization, PermissionCode.PAYMENT_REGISTER, membership=membership):
        raise PermissionDenied('Payment permission in the active tenant is required for cable sales.')


def roll_summary(*, organization, product_id):
    return CableRoll.objects.unscoped().filter(
        tenant=organization, organization=organization,
        opening__tenant=organization, opening__rule__meter_product_id=product_id,
    ).aggregate(total=Sum('remaining_meters'), longest=Max('remaining_meters'))


def verified_rolls(*, organization, product, quantity):
    rolls = list(CableRoll.objects.unscoped().select_for_update().select_related('opening').filter(
        tenant=organization, organization=organization, opening__tenant=organization,
        opening__organization=organization, opening__rule__tenant=organization,
        opening__rule__meter_product=product,
    ).order_by('pk'))
    if sum(roll.remaining_meters for roll in rolls) != quantity:
        raise InventoryError('Cable roll balance differs from SKU stock. Count and reconcile this SKU before selling or opening.')
    return rolls


def choose_roll(rolls, quantity):
    eligible = [roll for roll in rolls if roll.remaining_meters >= quantity]
    if not eligible:
        raise InventoryError('No single roll can supply the whole continuous length. An authorized user must confirm opening one new box; existing remainders are preserved.')
    return min(eligible, key=lambda roll: (roll.remaining_meters, roll.pk))


def validate_piece_lengths(total, lengths):
    return (
        isinstance(lengths, (list, tuple)) and 2 <= len(lengths) <= 100
        and all(type(length) is int and length > 0 for length in lengths)
        and sum(lengths) == total
    )


def allocate_pieces(rolls, total, lengths):
    if not validate_piece_lengths(total, lengths):
        raise InventoryError('Enter at least two positive whole cable lengths that add up to the total.')
    remaining = {roll.pk: roll.remaining_meters for roll in rolls}
    allocation = [None] * len(lengths)
    for index in sorted(range(len(lengths)), key=lambda position: -lengths[position]):
        length = lengths[index]
        roll = min(
            (roll for roll in rolls if remaining[roll.pk] >= length),
            key=lambda candidate: (remaining[candidate.pk], candidate.pk),
            default=None,
        )
        if roll is None:
            raise InventoryError('Opened rolls cannot supply the agreed cable lengths. Review the pieces before payment.')
        remaining[roll.pk] -= length
        allocation[index] = (roll, length)
    return allocation


def consume(roll, quantity):
    before = roll.remaining_meters
    # Difference of rounded cumulative values preserves every cent on depletion.
    total = money(roll.remaining_cost) - money(
        roll.opening.transferred_cost * (before - quantity) / roll.opening.meters
    )
    roll.remaining_meters -= int(quantity)
    roll.remaining_cost -= total
    if not roll.remaining_meters:
        roll.remaining_cost = Decimal(0)
    roll.save(update_fields=['remaining_meters', 'remaining_cost'])
    return total
