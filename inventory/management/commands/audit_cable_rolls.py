from django.core.management.base import BaseCommand, CommandError
from inventory.models import BoxOpeningRule, InventoryBalance, CableRoll
from django.db.models import Sum, Max


class Command(BaseCommand):
    help = 'Read-only all-tenant cable roll reconciliation. Contains inventory quantities; operator use only.'

    def add_arguments(self, parser):
        parser.add_argument('--fail-on-drift', action='store_true')

    def handle(self, *args, **options):
        drift = 0
        for rule in BoxOpeningRule.objects.unscoped().select_related('meter_product').order_by('tenant_id', 'pk').iterator():
            balance = InventoryBalance.objects.unscoped().filter(product_id=rule.meter_product_id).first()
            summary = CableRoll.objects.unscoped().filter(tenant_id=rule.tenant_id,
                organization_id=rule.tenant_id, opening__rule=rule).aggregate(total=Sum('remaining_meters'), longest=Max('remaining_meters'))
            total = summary['total'] or 0
            actual = balance.quantity if balance else 0
            valid = (actual == total == rule.meter_product.quantity == rule.meter_product.stock
                and rule.tenant_id == rule.organization_id == rule.meter_product.tenant_id
                and (balance is None or balance.tenant_id == balance.organization_id == rule.tenant_id))
            drift += not valid
            self.stdout.write(f'tenant={rule.tenant_id} rule={rule.pk} sku={rule.meter_product_id} balance={actual} rolls={total} longest={summary["longest"] or 0} status={"OK" if valid else "COUNT_REQUIRED"}')
        self.stdout.write(f'count_required={drift}')
        if drift and options['fail_on_drift']:
            raise CommandError('Cable balances need physical counting and reviewed reconciliation; no data changed.')
