from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from users.tenant_models import TenantScopedManager
from products.packaging_snapshots import sales_constraints, validate_snapshot


class BillingDocument(models.Model):
    class SalePricingCategory(models.TextChoices):
        CUSTOMER_TIER = "customer_tier", "Customer category (automatic)"
        STANDARD = "standard", "Standard"
        TECHNICIAN = "technician", "Technician"
        WHOLESALE = "wholesale", "Wholesale"
        LEGACY_RETAIL = "retail", "Legacy Retail"

    class DocumentType(models.TextChoices):
        QUOTATION = "quotation", "Quotation"
        INVOICE = "invoice", "Invoice"
        CREDIT_NOTE = "credit_note", "Credit Note"
        RECEIPT = "receipt", "Receipt"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SENT = "sent", "Sent"
        ISSUED = "issued", "Issued"
        ACCEPTED = "accepted", "Accepted"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        EXPIRED = "expired", "Expired"
        CONVERTED = "converted", "Converted"
        PARTIALLY_PAID = "partially_paid", "Partially Paid"
        PAID = "paid", "Paid"
        VOID = "void", "Void"
        SUPERSEDED = "superseded", "Superseded"
        CANCELLED = "cancelled", "Cancelled"
        REISSUED = "reissued", "Reissued"

    class InvoiceStatus(models.TextChoices):
        DRAFT = "draft", "Draft"
        ISSUED = "issued", "Issued"
        PARTIALLY_PAID = "partially_paid", "Partially Paid"
        PAID = "paid", "Paid"
        VOID = "void", "Void"
        SUPERSEDED = "superseded", "Superseded"

    class QuotationStatus(models.TextChoices):
        DRAFT = "draft", "Draft"
        SENT = "sent", "Sent"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"
        EXPIRED = "expired", "Expired"
        CONVERTED = "converted", "Converted"

    organization = models.ForeignKey(
        "users.Organization",
        on_delete=models.PROTECT,
        related_name="billing_documents",
        db_index=True,
    )
    tenant = models.ForeignKey(
        "users.Organization",
        on_delete=models.PROTECT,
        related_name="tenant_billing_documents",
        db_index=True,
    )
    document_type = models.CharField(max_length=20, choices=DocumentType.choices, db_index=True)
    number = models.CharField(max_length=60)

    customer = models.ForeignKey("customers.Customer", on_delete=models.PROTECT, related_name="billing_documents")
    is_walk_in_sale = models.BooleanField(default=False, editable=False)
    walk_in_name_snapshot = models.CharField(max_length=200, blank=True, default='', editable=False)
    shipping_address_snapshot = models.CharField(max_length=500, blank=True, default='', editable=False)
    site = models.ForeignKey(
        "customers.CustomerSite",
        on_delete=models.PROTECT,
        related_name="billing_documents",
        null=True,
        blank=True,
        help_text="Optional when the whole document concerns one customer site.",
    )

    issue_date = models.DateField(db_index=True)
    issued_at = models.DateTimeField(null=True, blank=True, db_index=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    rejected_at = models.DateTimeField(null=True, blank=True)
    expired_at = models.DateTimeField(null=True, blank=True)
    converted_at = models.DateTimeField(null=True, blank=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    due_date = models.DateField(blank=True, null=True, db_index=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True)
    version_number = models.PositiveIntegerField(default=1)
    parent_quotation = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="child_quotation_versions",
        limit_choices_to={"document_type": DocumentType.QUOTATION},
    )
    root_quotation = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quotation_version_history",
        limit_choices_to={"document_type": DocumentType.QUOTATION},
    )
    is_current_version = models.BooleanField(default=True, db_index=True)

    currency = models.CharField(max_length=10, default="TZS")
    sale_pricing_category = models.CharField(
        max_length=20,
        choices=SalePricingCategory.choices,
        default=SalePricingCategory.CUSTOMER_TIER,
        db_index=True,
        help_text="Select the customer pricing category intentionally for this transaction.",
    )
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("18.00"))
    tax_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    total = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    balance_brought_forward = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text="Outstanding customer balance captured when this invoice was created.",
    )
    notes = models.TextField(blank=True, default="")

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_billing_documents",
        null=True,
        blank=True,
    )
    created_by_membership = models.ForeignKey(
        "users.TenantMembership", on_delete=models.PROTECT, null=True, blank=True,
        related_name="created_billing_documents",
    )
    responsible_membership = models.ForeignKey(
        "users.TenantMembership", on_delete=models.PROTECT, null=True, blank=True,
        related_name="responsible_billing_documents",
    )
    issued_by_membership = models.ForeignKey(
        "users.TenantMembership", on_delete=models.PROTECT, null=True, blank=True,
        related_name="issued_billing_documents",
    )
    payment_recorded_by_membership = models.ForeignKey(
        "users.TenantMembership", on_delete=models.PROTECT, null=True, blank=True,
        related_name="payment_recorded_billing_documents",
    )
    last_modified_by_membership = models.ForeignKey(
        "users.TenantMembership", on_delete=models.PROTECT, null=True, blank=True,
        related_name="last_modified_billing_documents",
    )

    invoice = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="receipts",
        limit_choices_to={"document_type": DocumentType.INVOICE},
    )
    original_invoice = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reissued_versions",
        limit_choices_to={"document_type": DocumentType.INVOICE},
    )
    superseded_by = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="superseded_invoices",
        limit_choices_to={"document_type": DocumentType.INVOICE},
    )
    corrected_invoice = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="correction_credit_notes",
        limit_choices_to={"document_type": DocumentType.INVOICE},
    )
    source_quotation = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="generated_invoices",
        limit_choices_to={"document_type": DocumentType.QUOTATION},
    )
    converted_invoice = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="source_quotation_versions",
        limit_choices_to={"document_type": DocumentType.INVOICE},
    )
    payment_date = models.DateField(blank=True, null=True)
    payment_method = models.CharField(max_length=50, blank=True, default="")
    cash_received = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        blank=True,
        null=True,
        editable=False,
        help_text="Cash tendered for a receipt; null for non-cash and legacy records.",
    )
    payment_reference = models.CharField(
        max_length=80,
        blank=True,
        default="",
        help_text="Optional idempotency key (e.g., bank slip id, mobile money txn id).",
    )

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    objects = TenantScopedManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "document_type", "number", "version_number"],
                condition=models.Q(document_type="quotation"),
                name="uniq_quotation_version_number_per_tenant",
            ),
            models.UniqueConstraint(
                fields=["tenant", "document_type", "number"],
                condition=~models.Q(document_type="quotation"),
                name="uniq_non_quotation_number_per_tenant",
            ),
            models.UniqueConstraint(
                fields=["tenant", "payment_reference"],
                name="uniq_payment_reference_per_tenant",
                condition=~models.Q(payment_reference=""),
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "document_type", "issue_date"]),
            models.Index(fields=["organization", "document_type", "status"]),
            models.Index(fields=["organization", "document_type", "number"], name="billing_doc_org_type_num_idx"),
            models.Index(fields=["organization", "document_type", "customer", "issue_date"], name="billing_doc_org_cust_date_idx"),
            models.Index(fields=["organization", "document_type", "due_date"], name="billing_doc_org_due_idx"),
            models.Index(fields=["organization", "document_type", "total"], name="billing_doc_org_total_idx"),
            models.Index(fields=["organization", "root_quotation", "version_number"]),
            models.Index(fields=["tenant", "document_type", "issue_date"]),
            models.Index(fields=["tenant", "status", "issue_date"]),
            models.Index(fields=["tenant", "payment_reference"]),
        ]
        ordering = ["-issue_date", "-created_at"]

    def __str__(self) -> str:
        return f"{self.get_document_type_display()} #{self.number}"

    @property
    def display_customer_name(self) -> str:
        return self.walk_in_name_snapshot if self.is_walk_in_sale else self.customer.name

    @classmethod
    def invoice_status_choices(cls):
        allowed = {
            cls.InvoiceStatus.DRAFT,
            cls.InvoiceStatus.ISSUED,
            cls.InvoiceStatus.PARTIALLY_PAID,
            cls.InvoiceStatus.PAID,
            cls.InvoiceStatus.VOID,
            cls.InvoiceStatus.SUPERSEDED,
        }
        return [choice for choice in cls.Status.choices if choice[0] in allowed]

    @classmethod
    def quotation_status_choices(cls):
        allowed = {
            cls.QuotationStatus.DRAFT,
            cls.QuotationStatus.SENT,
            cls.QuotationStatus.ACCEPTED,
            cls.QuotationStatus.REJECTED,
            cls.QuotationStatus.EXPIRED,
            cls.QuotationStatus.CONVERTED,
        }
        return [choice for choice in cls.Status.choices if choice[0] in allowed]

    @property
    def can_edit(self) -> bool:
        if self.document_type == self.DocumentType.INVOICE:
            return self.status == self.InvoiceStatus.DRAFT
        if self.document_type == self.DocumentType.QUOTATION:
            return self.status == self.QuotationStatus.DRAFT and self.is_current_version
        return False

    @property
    def can_convert(self) -> bool:
        return self.document_type == self.DocumentType.QUOTATION and self.status in {
            self.QuotationStatus.DRAFT,
            self.QuotationStatus.SENT,
            self.QuotationStatus.ACCEPTED,
        }

    def save(self, *args, **kwargs):
        if self.pk:
            previous = type(self).objects.unscoped().filter(pk=self.pk).only("document_type", "status", "number").first()
            if previous is not None and not getattr(self, "_allow_direct_edit", False):
                if previous.number != self.number:
                    raise ValidationError({"number": "An assigned document number cannot be changed."})
                if previous.document_type == self.DocumentType.QUOTATION:
                    raise ValidationError("Quotation versions are immutable. Create a new version instead.")
                if previous.document_type == self.DocumentType.INVOICE and previous.status in {
                    self.Status.SENT,
                    self.Status.ISSUED,
                    self.Status.PARTIALLY_PAID,
                    self.Status.PAID,
                    self.Status.VOID,
                    self.Status.SUPERSEDED,
                }:
                    raise ValidationError(
                        "This invoice has already been issued. To modify it, create a credit note or void and reissue."
                    )
        if self.tenant_id is None and self.organization_id is not None:
            self.tenant_id = self.organization_id
        if self.organization_id is None and self.tenant_id is not None:
            self.organization_id = self.tenant_id
        if self.organization_id and self.tenant_id and self.organization_id != self.tenant_id:
            self.organization_id = self.tenant_id
        if self.customer_id and self.customer.tenant_id != self.tenant_id:
            raise ValidationError({"customer": "Customer must belong to the document tenant."})
        if self.site_id and (
            self.site.tenant_id != self.tenant_id or self.site.customer_id != self.customer_id
        ):
            raise ValidationError({"site": "Site must belong to the document customer and tenant."})
        if self.created_by_membership_id is None and self.created_by_id and self.tenant_id:
            from users.models import TenantMembership

            inferred = TenantMembership.objects.filter(
                tenant_id=self.tenant_id, user_id=self.created_by_id, is_active=True
            ).first()
            if inferred is not None:
                self.created_by_membership = inferred
                if self.responsible_membership_id is None:
                    self.responsible_membership = inferred
                if self.status != self.Status.DRAFT and self.issued_by_membership_id is None:
                    self.issued_by_membership = inferred
                if self.document_type == self.DocumentType.RECEIPT and self.payment_recorded_by_membership_id is None:
                    self.payment_recorded_by_membership = inferred
                if self.last_modified_by_membership_id is None:
                    self.last_modified_by_membership = inferred
        for field_name in (
            "created_by_membership", "responsible_membership", "issued_by_membership",
            "payment_recorded_by_membership", "last_modified_by_membership",
        ):
            membership = getattr(self, field_name, None)
            if membership is not None and membership.tenant_id != self.tenant_id:
                raise ValidationError({field_name: "Membership must belong to the document tenant."})
        if self.pk and previous is not None and previous.status != self.Status.DRAFT:
            stored = type(self).objects.unscoped().filter(pk=self.pk).values(
                "created_by_membership_id", "responsible_membership_id"
            ).first()
            if stored and (
                stored["created_by_membership_id"] != self.created_by_membership_id
                or stored["responsible_membership_id"] != self.responsible_membership_id
            ) and not getattr(self, "_allow_manager_reassignment", False):
                raise ValidationError("Issued financial document ownership is immutable.")
        super().save(*args, **kwargs)


class BillingLineItem(models.Model):
    cable_pieces = models.JSONField(default=list, blank=True)

    @property
    def cable_piece_display(self):
        return " + ".join(f"{length} m" for length in self.cable_pieces)

    packaging = models.ForeignKey('products.ProductPackaging', on_delete=models.PROTECT, null=True, blank=True, editable=False)
    packaging_version = models.PositiveIntegerField(null=True, blank=True, editable=False)
    unit_factor = models.DecimalField(max_digits=16, decimal_places=6, null=True, blank=True, editable=False)
    base_quantity = models.DecimalField(max_digits=16, decimal_places=6, null=True, blank=True, editable=False)
    class BillingBehavior(models.TextChoices):
        ONE_TIME = "one_time", "One time"
        RECURRING_MONTHLY = "recurring_monthly", "Recurring monthly"

    class PricingMode(models.TextChoices):
        STANDARD = "standard", "Standard"
        TECHNICIAN = "technician", "Technician"
        RETAIL = "retail", "Retail"
        WHOLESALE = "wholesale", "Wholesale"
        PROMOTION = "promotion", "Promotion"
        MANUAL = "manual", "Manual"

    organization = models.ForeignKey(
        "users.Organization",
        on_delete=models.PROTECT,
        related_name="billing_line_items",
        db_index=True,
    )
    tenant = models.ForeignKey(
        "users.Organization",
        on_delete=models.PROTECT,
        related_name="tenant_billing_line_items",
        db_index=True,
    )
    document = models.ForeignKey(BillingDocument, on_delete=models.CASCADE, related_name="items")

    product = models.ForeignKey("products.Product", on_delete=models.PROTECT, null=True, blank=True)
    package = models.ForeignKey("services.Package", on_delete=models.PROTECT, null=True, blank=True)
    internet_service = models.ForeignKey(
        "customers.InternetService",
        on_delete=models.PROTECT,
        related_name="billing_line_items",
        null=True,
        blank=True,
    )
    subscription = models.ForeignKey(
        "CustomerSubscription",
        on_delete=models.PROTECT,
        related_name="billing_line_items",
        null=True,
        blank=True,
    )
    description = models.TextField(blank=True, default="")

    quantity = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("1.00"))
    unit_snapshot = models.CharField(
        max_length=50,
        default="Unit",
        help_text="Immutable display unit captured when the document line is saved.",
    )
    base_unit_price = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    unit_price = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    discount_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0.00"))
    discount_reason = models.CharField(max_length=160, blank=True, default="")
    pricing_mode = models.CharField(max_length=20, choices=PricingMode.choices, default=PricingMode.RETAIL)
    billing_behavior = models.CharField(max_length=30, choices=BillingBehavior.choices, default=BillingBehavior.ONE_TIME)
    promotion = models.ForeignKey(
        "Promotion",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="billing_line_items",
    )
    line_total = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))

    created_at = models.DateTimeField(auto_now_add=True)
    objects = TenantScopedManager()

    class Meta:
        constraints = sales_constraints('bill')
        indexes = [
            models.Index(fields=["organization", "created_at"]),
            models.Index(fields=["organization", "document"]),
            models.Index(fields=["tenant", "document"]),
        ]

    def __str__(self) -> str:
        return f"Item for {self.document_id}"

    def save(self, *args, **kwargs):
        document = getattr(self, "document", None)
        if self.pk:
            document = type(self).objects.unscoped().select_related("document").get(pk=self.pk).document
        if document is not None and not getattr(self, "_allow_document_edit", False):
            if document.document_type == BillingDocument.DocumentType.QUOTATION:
                raise ValidationError("Quotation versions are immutable. Create a new version instead.")
            if document.document_type == BillingDocument.DocumentType.INVOICE and document.status in {
                BillingDocument.Status.SENT,
                BillingDocument.Status.ISSUED,
                BillingDocument.Status.PARTIALLY_PAID,
                BillingDocument.Status.PAID,
                BillingDocument.Status.VOID,
                BillingDocument.Status.SUPERSEDED,
            }:
                raise ValidationError(
                    "This invoice has already been issued. To modify it, create a credit note or void and reissue."
                )
        if self.tenant_id is None and self.organization_id is not None:
            self.tenant_id = self.organization_id
        if self.organization_id is None and self.tenant_id is not None:
            self.organization_id = self.tenant_id
        if self.organization_id and self.tenant_id and self.organization_id != self.tenant_id:
            self.organization_id = self.tenant_id
        if document is not None and document.tenant_id != self.tenant_id:
            raise ValidationError("Line item and document must belong to the same tenant.")
        if self.product_id and self.product.tenant_id != self.tenant_id:
            raise ValidationError("Product belongs to another tenant.")
        if self.package_id and self.package.tenant_id != self.tenant_id:
            raise ValidationError("Package belongs to another tenant.")
        if self.promotion_id and self.promotion.tenant_id != self.tenant_id:
            raise ValidationError("Promotion belongs to another tenant.")
        if self.internet_service_id:
            if self.internet_service.tenant_id != self.tenant_id:
                raise ValidationError("Internet service belongs to another tenant.")
            if document is not None and self.internet_service.customer_id != document.customer_id:
                raise ValidationError("Internet service belongs to another customer.")
            if document is not None and document.site_id and self.internet_service.site_id != document.site_id:
                raise ValidationError("Internet service belongs to another document site.")
        if self.subscription_id:
            if self.subscription.tenant_id != self.tenant_id:
                raise ValidationError("Subscription belongs to another tenant.")
            if document is not None and self.subscription.customer_id != document.customer_id:
                raise ValidationError("Subscription belongs to another customer.")
            if document is not None and document.site_id and self.subscription.site_id != document.site_id:
                raise ValidationError("Subscription belongs to another document site.")
            if self.internet_service_id and self.subscription.internet_service_id != self.internet_service_id:
                raise ValidationError("Line service and subscription context must agree.")
        if self.base_unit_price == Decimal("0.00"):
            self.base_unit_price = self.unit_price
        self.unit_snapshot = (self.unit_snapshot or "Unit").strip()
        validate_snapshot(self)
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        document = getattr(self, "document", None)
        if document is not None:
            if document.document_type == BillingDocument.DocumentType.QUOTATION:
                raise ValidationError("Quotation versions are immutable. Create a new version instead.")
            if document.document_type == BillingDocument.DocumentType.INVOICE and document.status in {
                BillingDocument.Status.SENT,
                BillingDocument.Status.ISSUED,
                BillingDocument.Status.PARTIALLY_PAID,
                BillingDocument.Status.PAID,
                BillingDocument.Status.VOID,
                BillingDocument.Status.SUPERSEDED,
            }:
                raise ValidationError(
                    "This invoice has already been issued. To modify it, create a credit note or void and reissue."
                )
        return super().delete(*args, **kwargs)


class DocumentSequence(models.Model):
    class DocumentType(models.TextChoices):
        QUOTATION = BillingDocument.DocumentType.QUOTATION
        INVOICE = BillingDocument.DocumentType.INVOICE
        CREDIT_NOTE = BillingDocument.DocumentType.CREDIT_NOTE
        RECEIPT = BillingDocument.DocumentType.RECEIPT

    organization = models.ForeignKey("users.Organization", on_delete=models.PROTECT, related_name="billing_sequences")
    tenant = models.ForeignKey(
        "users.Organization",
        on_delete=models.PROTECT,
        related_name="tenant_billing_sequences",
        db_index=True,
    )
    document_type = models.CharField(max_length=20, choices=DocumentType.choices)
    sequence_date = models.DateField(null=True, blank=True)
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    last_number = models.PositiveIntegerField(default=0)
    objects = TenantScopedManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "document_type", "year"],
                name="uniq_billing_sequence_per_tenant_year",
            ),
            models.UniqueConstraint(
                fields=["tenant", "document_type", "sequence_date"],
                condition=models.Q(document_type=BillingDocument.DocumentType.CREDIT_NOTE),
                name="uniq_credit_sequence_per_tenant_day",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "document_type", "sequence_date"]),
            models.Index(fields=["tenant", "document_type", "sequence_date"]),
            models.Index(
                fields=["tenant", "document_type", "year"],
                name="bill_seq_tenant_type_year_idx",
            ),
        ]

    def __str__(self) -> str:
        period = self.year if self.year is not None else self.sequence_date
        return f"{self.tenant_id}:{self.document_type}:{period}:{self.last_number}"

    def save(self, *args, **kwargs):
        if self.tenant_id is None and self.organization_id is not None:
            self.tenant_id = self.organization_id
        if self.organization_id is None and self.tenant_id is not None:
            self.organization_id = self.tenant_id
        if self.organization_id and self.tenant_id and self.organization_id != self.tenant_id:
            self.organization_id = self.tenant_id
        super().save(*args, **kwargs)


class Promotion(models.Model):
    class AppliesTo(models.TextChoices):
        PACKAGE = "package", "Package"
        PRODUCT = "product", "Product"
        CART = "cart", "Cart"

    class RewardType(models.TextChoices):
        PERCENT = "percent", "Percentage discount"
        FIXED = "fixed", "Fixed amount discount"
        FREE_MONTHS = "free_months", "Free subscription months"
        WHOLESALE_PRICE = "wholesale_price", "Wholesale price"

    organization = models.ForeignKey("users.Organization", on_delete=models.PROTECT, related_name="promotions", db_index=True)
    tenant = models.ForeignKey(
        "users.Organization",
        on_delete=models.PROTECT,
        related_name="tenant_promotions",
        db_index=True,
    )
    name = models.CharField(max_length=160)
    applies_to = models.CharField(max_length=20, choices=AppliesTo.choices)
    product = models.ForeignKey("products.Product", on_delete=models.PROTECT, null=True, blank=True, related_name="promotions")
    package = models.ForeignKey("services.Package", on_delete=models.PROTECT, null=True, blank=True, related_name="promotions")
    minimum_quantity = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("1.00"))
    minimum_months = models.PositiveIntegerField(default=1)
    minimum_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    reward_type = models.CharField(max_length=30, choices=RewardType.choices)
    reward_value = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    valid_from = models.DateField(null=True, blank=True)
    valid_until = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    objects = TenantScopedManager()

    class Meta:
        indexes = [
            models.Index(fields=["organization", "is_active", "applies_to"]),
            models.Index(fields=["tenant", "is_active", "applies_to"]),
            models.Index(fields=["organization", "name"], name="billing_promo_org_name_idx"),
            models.Index(fields=["organization", "reward_type"], name="billing_promo_org_reward_idx"),
            models.Index(fields=["organization", "valid_from", "valid_until"], name="billing_promo_org_valid_idx"),
        ]

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        if self.tenant_id is None and self.organization_id is not None:
            self.tenant_id = self.organization_id
        if self.organization_id is None and self.tenant_id is not None:
            self.organization_id = self.tenant_id
        if self.organization_id and self.tenant_id and self.organization_id != self.tenant_id:
            self.organization_id = self.tenant_id
        super().save(*args, **kwargs)

    def is_valid_for(self, *, when):
        if not self.is_active:
            return False
        if self.valid_from and when < self.valid_from:
            return False
        if self.valid_until and when > self.valid_until:
            return False
        return True


class CustomerSubscription(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        PAUSED = "paused", "Paused"
        CANCELLED = "cancelled", "Cancelled"

    organization = models.ForeignKey("users.Organization", on_delete=models.PROTECT, related_name="customer_subscriptions", db_index=True)
    tenant = models.ForeignKey(
        "users.Organization",
        on_delete=models.PROTECT,
        related_name="tenant_customer_subscriptions",
        db_index=True,
    )
    customer = models.ForeignKey("customers.Customer", on_delete=models.PROTECT, related_name="subscriptions")
    site = models.ForeignKey("customers.CustomerSite", on_delete=models.PROTECT, related_name="subscriptions", null=True, blank=True)
    internet_service = models.ForeignKey(
        "customers.InternetService",
        on_delete=models.PROTECT,
        related_name="subscriptions",
        null=True,
        blank=True,
    )
    package = models.ForeignKey("services.Package", on_delete=models.PROTECT, related_name="subscriptions")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    billing_day = models.PositiveSmallIntegerField(default=1)
    monthly_fee_at_signup = models.DecimalField(max_digits=12, decimal_places=2)
    paid_through_date = models.DateField(null=True, blank=True)
    promotion = models.ForeignKey(Promotion, on_delete=models.SET_NULL, null=True, blank=True, related_name="subscriptions")
    created_at = models.DateTimeField(auto_now_add=True)
    objects = TenantScopedManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "customer", "site", "package"],
                condition=models.Q(status="active", internet_service__isnull=True),
                name="uniq_active_subscription_per_tenant_site_package",
            ),
            models.UniqueConstraint(
                fields=["tenant", "internet_service"],
                condition=models.Q(status="active", internet_service__isnull=False),
                name="uniq_active_subscription_per_internet_service",
            ),
            models.CheckConstraint(
                condition=models.Q(end_date__isnull=True) | models.Q(end_date__gte=models.F("start_date")),
                name="subscription_end_not_before_start",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status"]),
            models.Index(fields=["tenant", "status"]),
            models.Index(fields=["customer", "status"]),
            models.Index(fields=["site", "status"]),
            models.Index(fields=["package", "status"]),
        ]

    def __str__(self) -> str:
        site_name = self.site.name if self.site_id and self.site_id is not None else "Main Office"
        return f"{self.customer} - {site_name} - {self.package}"

    def save(self, *args, **kwargs):
        if self.tenant_id is None and self.organization_id is not None:
            self.tenant_id = self.organization_id
        if self.organization_id is None and self.tenant_id is not None:
            self.organization_id = self.tenant_id
        if self.organization_id and self.tenant_id and self.organization_id != self.tenant_id:
            self.organization_id = self.tenant_id
        if self.customer_id and self.customer.tenant_id != self.tenant_id:
            raise ValidationError("Subscription customer belongs to another tenant.")
        if self.package_id and self.package.tenant_id != self.tenant_id:
            raise ValidationError("Subscription package belongs to another tenant.")
        if self.site_id and self.site.tenant_id != self.tenant_id:
            raise ValidationError("Subscription site belongs to another tenant.")
        if self.site_id and self.site.customer_id != self.customer_id:
            raise ValidationError("Subscription site belongs to another customer.")
        if self.internet_service_id:
            if self.internet_service.tenant_id != self.tenant_id:
                raise ValidationError("Subscription Internet service belongs to another tenant.")
            if self.internet_service.customer_id != self.customer_id:
                raise ValidationError("Subscription Internet service belongs to another customer.")
            if self.site_id and self.internet_service.site_id != self.site_id:
                raise ValidationError("Subscription Internet service belongs to another site.")
        if self.site_id is None and self.customer_id is not None:
            from customers.models import Customer
            from customers.services import CustomerService

            customer = Customer.all_objects.filter(pk=self.customer_id).first()
            if customer is not None and self.organization_id is not None:
                self.site = CustomerService.ensure_primary_site(organization=self.organization, customer=customer)
        super().save(*args, **kwargs)


class BillingSheet(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        INVOICED = "invoiced", "Invoiced"

    organization = models.ForeignKey(
        "users.Organization",
        on_delete=models.PROTECT,
        related_name="billing_sheets",
        db_index=True,
    )
    tenant = models.ForeignKey(
        "users.Organization",
        on_delete=models.PROTECT,
        related_name="tenant_billing_sheets",
        db_index=True,
    )
    customer = models.ForeignKey("customers.Customer", on_delete=models.PROTECT, related_name="billing_sheets")
    reference_number = models.CharField(max_length=60, db_index=True)
    title = models.CharField(max_length=200)
    notes = models.TextField(blank=True, default="")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN, db_index=True)
    invoice = models.ForeignKey(
        BillingDocument,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="source_billing_sheets",
        limit_choices_to={"document_type": BillingDocument.DocumentType.INVOICE},
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_billing_sheets",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    objects = TenantScopedManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "reference_number"],
                name="uniq_billing_sheet_ref_per_tenant",
            )
        ]
        indexes = [
            models.Index(fields=["organization", "status", "created_at"]),
            models.Index(fields=["tenant", "status", "created_at"]),
            models.Index(fields=["organization", "customer", "status"]),
        ]
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.reference_number} — {self.title}"

    def save(self, *args, **kwargs):
        if self.tenant_id is None and self.organization_id is not None:
            self.tenant_id = self.organization_id
        if self.organization_id is None and self.tenant_id is not None:
            self.organization_id = self.tenant_id
        if self.organization_id and self.tenant_id and self.organization_id != self.tenant_id:
            self.organization_id = self.tenant_id
        super().save(*args, **kwargs)

    @property
    def is_open(self) -> bool:
        return self.status == self.Status.OPEN

    @property
    def subtotal(self) -> Decimal:
        return sum((item.total_price for item in self.items.all()), Decimal("0.00"))


class BillingItem(models.Model):
    tenant = models.ForeignKey(
        "users.Organization", on_delete=models.PROTECT, related_name="tenant_billing_items",
        db_index=True,
    )
    billing_sheet = models.ForeignKey(BillingSheet, on_delete=models.CASCADE, related_name="items")
    description = models.CharField(max_length=300)
    quantity = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("1.00"))
    unit_price = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    total_price = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    objects = TenantScopedManager()

    class Meta:
        ordering = ["created_at"]

    def __str__(self) -> str:
        return self.description

    def save(self, *args, **kwargs):
        if self.billing_sheet_id:
            self.tenant_id = self.billing_sheet.tenant_id
        self.total_price = (self.quantity * self.unit_price).quantize(Decimal("0.01"))
        super().save(*args, **kwargs)


class SubscriptionPeriod(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        INVOICED = "invoiced", "Invoiced"
        PAID = "paid", "Paid"
        OVERDUE = "overdue", "Overdue"
        WAIVED = "waived", "Waived"
        CANCELLED = "cancelled", "Cancelled"

    organization = models.ForeignKey("users.Organization", on_delete=models.PROTECT, related_name="subscription_periods", db_index=True)
    tenant = models.ForeignKey(
        "users.Organization",
        on_delete=models.PROTECT,
        related_name="tenant_subscription_periods",
        db_index=True,
    )
    subscription = models.ForeignKey(CustomerSubscription, on_delete=models.PROTECT, related_name="periods")
    period_start = models.DateField(db_index=True)
    period_end = models.DateField(db_index=True)
    months = models.PositiveIntegerField(default=1)
    free_months = models.PositiveIntegerField(default=0)
    original_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    final_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    invoice = models.ForeignKey(BillingDocument, on_delete=models.PROTECT, null=True, blank=True, related_name="subscription_periods")
    receipt = models.ForeignKey(BillingDocument, on_delete=models.PROTECT, null=True, blank=True, related_name="paid_subscription_periods")
    promotion = models.ForeignKey(Promotion, on_delete=models.SET_NULL, null=True, blank=True, related_name="subscription_periods")
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    objects = TenantScopedManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["subscription", "period_start"], name="uniq_subscription_period_start")
        ]
        indexes = [
            models.Index(fields=["organization", "status", "period_start"]),
            models.Index(fields=["tenant", "status", "period_start"]),
            models.Index(fields=["invoice"]),
        ]

    def __str__(self) -> str:
        return f"{self.subscription_id}: {self.period_start} - {self.status}"

    def save(self, *args, **kwargs):
        if self.tenant_id is None and self.organization_id is not None:
            self.tenant_id = self.organization_id
        if self.organization_id is None and self.tenant_id is not None:
            self.organization_id = self.tenant_id
        if self.organization_id and self.tenant_id and self.organization_id != self.tenant_id:
            self.organization_id = self.tenant_id
        super().save(*args, **kwargs)
