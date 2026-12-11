from uuid import UUID

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from inventory.box_opening_transition import transition_to_box_opening
from inventory.services import InventoryError
from products.models import Product
from users.models import Organization
from users.tenant_context import get_current_tenant, is_scope_required, set_current_tenant


class Command(BaseCommand):
    help = 'Reclassify counted packaging stock into a box-opening SKU pair. Posts an audited transfer.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant-id', type=int, required=True)
        parser.add_argument('--actor-id', type=int, required=True)
        parser.add_argument('--meter-sku', required=True)
        parser.add_argument('--package-id', type=int, required=True)
        parser.add_argument('--packaging-version', type=int, required=True)
        parser.add_argument('--boxes', type=int, required=True)
        parser.add_argument('--meters', type=int, required=True)
        parser.add_argument('--abandon-draft', type=int, action='append', default=[])
        parser.add_argument('--request-key', type=UUID, required=True)
        parser.add_argument('--reason', required=True)
        parser.add_argument('--apply', action='store_true', required=True)

    def handle(self, *, tenant_id, actor_id, meter_sku, package_id, packaging_version, boxes, meters,
               abandon_draft, request_key, reason, **options):
        organization = Organization.objects.filter(pk=tenant_id, is_active=True).first()
        actor = get_user_model().objects.filter(pk=actor_id, is_active=True).first()
        if organization is None or actor is None:
            raise CommandError('Select an active business and operator.')
        previous = get_current_tenant(), is_scope_required()
        set_current_tenant(organization, scope_required=True)
        try:
            meter = Product.objects.filter(tenant=organization, organization=organization,
                                           sku=meter_sku.strip().upper()).first()
            if meter is None:
                raise CommandError('Meter SKU is unavailable in this business.')
            try:
                rule = transition_to_box_opening(
                    organization=organization, actor=actor, meter_id=meter.pk, package_id=package_id,
                    expected_version=packaging_version, expected_boxes=boxes, expected_meters=meters,
                    draft_ids=abandon_draft, request_key=request_key, reason=reason,
                )
            except (PermissionDenied, InventoryError, ValidationError) as exc:
                raise CommandError(str(exc)) from exc
        finally:
            set_current_tenant(previous[0], scope_required=previous[1])
        self.stdout.write(self.style.SUCCESS(
            f'BOX-TRANSFER-{rule.pk}: {rule.box_product.sku} (box) linked to '
            f'{rule.meter_product.sku} (meter), {rule.meters_per_box} m per box.'
        ))
