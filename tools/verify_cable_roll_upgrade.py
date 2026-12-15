"""Run through manage.py shell only in the isolated synthetic packaging Compose runtime.
Creates a disposable synthetic database; never accepts an office database or user.
"""
from decimal import Decimal
from uuid import uuid4
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
if connection.settings_dict['NAME'] != 'jims_packaging' or connection.settings_dict['USER'] != 'packaging':
    raise RuntimeError('Synthetic packaging database required')
upgrade_database = 'jims_cable_upgrade_' + uuid4().hex[:12]
with connection.cursor() as cursor:
    cursor.execute('CREATE DATABASE ' + connection.ops.quote_name(upgrade_database))
connection.close()
connection.settings_dict['NAME'] = upgrade_database
executor = MigrationExecutor(connection)
old = [('inventory', '0024_box_opening')]
executor.migrate(old)
apps = executor.loader.project_state(old).apps
Org = apps.get_model('users', 'Organization')
User = apps.get_model('auth', 'User')
Product = apps.get_model('products', 'Product')
Rule = apps.get_model('inventory', 'BoxOpeningRule')
Opening = apps.get_model('inventory', 'BoxOpening')
Balance = apps.get_model('inventory', 'InventoryBalance')
Movement = apps.get_model('inventory', 'StockMovement')
org = Org.objects.create(name='Synthetic migration rehearsal', slug='synthetic-upgrade')
actor = User.objects.create(username='synthetic-upgrade')
scope = dict(tenant_id=org.pk, organization_id=org.pk)
box = Product.objects.create(**scope, name='Synthetic box', sku='SYN-BOX', quantity=1, stock=1, buying_price=100, selling_price=200)
meter = Product.objects.create(**scope, name='Synthetic meter', sku='SYN-M', quantity=305, stock=305, buying_price=1, selling_price=3)
rule = Rule.objects.create(**scope, box_product=box, meter_product=meter, meters_per_box=305)
opening = Opening.objects.create(**scope, rule=rule, request_key=uuid4(), meters=305, transferred_cost=100, created_by_id=actor.pk)
Balance.objects.create(**scope, product=meter, quantity=305, average_cost=Decimal('0.327869'))
for product, quantity, after, kind in [(box,-1,1,'box_open_out'), (meter,305,305,'box_open_in')]:
    Movement.objects.create(**scope, product=product, quantity=quantity, balance_after=after, movement_type=kind, unit_cost=100 if quantity < 0 else Decimal('0.327869'), box_opening=opening, created_by_id=actor.pk)
before = list(Movement.objects.values_list('pk','quantity','unit_cost'))
executor = MigrationExecutor(connection)
executor.migrate([('inventory', '0025_continuous_cable_rolls')])
apps = executor.loader.project_state([('inventory', '0025_continuous_cable_rolls')]).apps
roll = apps.get_model('inventory', 'CableRoll').objects.get(opening_id=opening.pk)
assert roll.remaining_meters == 305 and roll.remaining_cost == Decimal(100)
assert before == list(apps.get_model('inventory', 'StockMovement').objects.values_list('pk','quantity','unit_cost'))
print('UPGRADE 0024 -> 0025 PASS: proven roll backfilled; posted movement snapshots unchanged')
