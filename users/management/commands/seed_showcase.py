"""Create synthetic walkthrough data for the local InternetMS showcase."""

from datetime import timedelta
from decimal import Decimal
from secrets import token_urlsafe

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from billing.models import CustomerSubscription
from billing.services import BillingService, SubscriptionBillingService
from customers.models import Customer, InternetCustomer
from customers.services import CustomerService
from inventory.models import Purchase, PurchaseLine, Supplier
from inventory.services import InventoryService
from products.creation import save_purchase_product
from products.models import Product, UnitOfMeasure
from services.models import Package
from users.models import Organization, TenantMembership
from work_reports.services import approve_report, create_report, submit_report


ROLES = {
    'demo-manager': ('Demo', 'Manager', TenantMembership.BaseRole.ADMIN_MANAGER),
    'demo-sales': ('Demo', 'Sales', TenantMembership.BaseRole.SALES),
    'demo-technician': ('Demo', 'Technician', TenantMembership.BaseRole.TECHNICIAN),
}


class Command(BaseCommand):
    help = 'Seed the empty local showcase with fictional data and generate three local logins.'

    def handle(self, *args, **options):
        if settings.SETTINGS_MODULE != 'internetservices.showcase_settings':
            raise CommandError('Use --settings=internetservices.showcase_settings.')

        credentials = self.seed()
        self.stdout.write(self.style.SUCCESS('Created the fictional Kifaru Connect workspace.'))
        self.stdout.write('Local usernames and generated passwords (shown once):')
        for username, password in credentials.items():
            self.stdout.write(f'  {username}  {password}')

    @transaction.atomic
    def seed(self):
        users = get_user_model()
        if Organization.objects.exclude(slug__in=['default', 'default-tenant']).exists() or users.objects.exists():
            raise CommandError('This showcase already contains workspace data. Use a fresh checkout to seed again.')
        organization = Organization.objects.create(name='Kifaru Connect · Demo', slug='kifaru-connect-demo')
        credentials = {}
        memberships = {}
        for username, (first_name, last_name, role) in ROLES.items():
            password = token_urlsafe(18)
            user = users.objects.create_user(
                username=username, password=password, first_name=first_name, last_name=last_name,
                email=f'{username}@example.test',
            )
            credentials[username] = password
            memberships[username] = TenantMembership.objects.create(tenant=organization, user=user, base_role=role)

        today = timezone.localdate()
        manager = memberships['demo-manager']
        customers = seed_subscriptions(organization, manager.user, today)
        seed_inventory(organization, manager.user, today)
        seed_work_reports(manager, memberships['demo-technician'], customers, today)
        return credentials


def seed_subscriptions(organization, actor, today):
    period_start = today.replace(day=1)
    start_date = (period_start - timedelta(days=1)).replace(day=1)
    package = Package.objects.create(
        tenant=organization, name='Business Fibre 30', package_type='indoor',
        speed='30 Mbps', monthly_fee=Decimal('65000'), setup_fee=Decimal('0'),
        description='Business internet for the fictional evaluation workspace.',
    )
    customers = []
    for slug, name, location, paid in (
        ('baobab-studio', 'Baobab Design Studio', 'Moshi', True),
        ('miale-market', 'Miale Market', 'Moshi', False),
        ('upinde-office', 'Upinde Office Supplies', 'Arusha', False),
    ):
        customer = CustomerService.create_customer_with_primary_service(
            organization=organization, actor=actor, customer_type='internet',
            customer_instance=Customer(
                name=name, customer_type='internet', email=f'{slug}@example.test', location=location,
            ),
            packages=[package],
            internet_profile_instance=InternetCustomer(package_type='indoor', start_date=start_date),
        )
        customers.append(customer)
        subscription = CustomerSubscription.objects.get(tenant=organization, customer=customer)
        period = SubscriptionBillingService.create_period(
            organization=organization, subscription=subscription, period_start=period_start,
        )
        invoice = SubscriptionBillingService.create_invoice_for_period(
            organization=organization, created_by=actor, period=period, due_date=today + timedelta(days=7),
        )
        if paid:
            BillingService.create_receipt_from_invoice(
                organization=organization, created_by=actor, invoice_id=invoice.pk,
                amount_paid=invoice.total, payment_method='cash', payment_reference='DEMO-RECEIPT-001',
            )
    return customers


def seed_inventory(organization, actor, today):
    unit = UnitOfMeasure.objects.create(tenant=organization, name='Piece', symbol='pc')
    supplier = Supplier.objects.create(
        tenant=organization, company_name='Rift Valley Demo Supply',
        email='supply@example.test', created_by=actor,
    )
    purchase = Purchase.objects.create(
        tenant=organization, supplier=supplier, reference_number='DEMO-PO-001',
        purchase_date=today, created_by=actor,
    )
    for name, quantity, cost, price, reorder_level in (
        ('Dual-Band Wi-Fi Router', 16, '78000', '115000', 5),
        ('8-Port Gigabit Switch', 8, '45000', '72000', 3),
        ('Indoor Access Point', 4, '95000', '145000', 5),
        ('Cat6 Patch Cable · 3 m', 24, '3800', '7000', 10),
        ('Wall Mount Kit', 10, '7500', '12000', 4),
    ):
        product = save_purchase_product(
            Product(
                name=name, quantity=Decimal('0'), sales_unit=unit, measure_unit=unit.label,
                buying_price=Decimal(cost), selling_price=Decimal(price), reorder_threshold=Decimal(reorder_level),
            ),
            organization=organization, actor=actor,
        )
        PurchaseLine.objects.create(purchase=purchase, product=product, quantity=quantity, unit_cost=Decimal(cost))
    InventoryService.confirm_purchase(organization=organization, purchase_id=purchase.pk, actor=actor)


def seed_work_reports(manager, technician, customers, today):
    for customer, title, description, approved in (
        (customers[0], 'Install fibre handoff', 'Installed the indoor handoff and verified connectivity.', True),
        (customers[1], 'Resolve intermittent Wi-Fi', 'Repositioned the access point and tested coverage.', False),
    ):
        report = create_report(
            membership=technician,
            cleaned_data={
                'customer': customer, 'work_title': title, 'work_location': customer.location,
                'activity_description': description, 'agreed_amount': Decimal('35000'),
            },
            service_days=[{'service_date': today - timedelta(days=1), 'activity_note': description}],
        )
        submit_report(report_id=report.pk, membership=technician)
        if approved:
            approve_report(report_id=report.pk, membership=manager)
