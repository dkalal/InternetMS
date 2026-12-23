from decimal import Decimal
from uuid import uuid4
from django import forms
from django.forms import formset_factory
from internetservices.tailwind import apply_tailwind
from products.models import ProductPackaging, UnitOfMeasure
from .models import ContainerAllocation


PACKAGING_ADMIN_ERRORS = {
    'base_unit_required': 'Set a stock unit on the product page first.',
    'same_unit': 'Choose a package type that is different from the stock unit.',
    'price_below_cost': 'Each selling price must be higher than the cost of the stock in one pack.',
    'open_purchases': 'Complete or cancel any draft purchases for this product first.',
    'open_carts': 'Complete or close any open carts for this product first.',
    'open_sales': 'Deal with open quotations and unpaid invoices for this product first.',
    'prepare_balance': 'Confirm the stock on hand before you enter your pack count.',
    'stock_mismatch': 'The product and stock records show different amounts. Correct the stock records first.',
    'stale_settings': 'The stock or pack details changed. Reload this page, check the latest details and try again.',
    'unavailable': 'You cannot turn pack sales on or off right now.',
    'already_changed': 'Pack sales are already set this way. Reload the page to see the current setting.',
    'disable_blocked': 'To turn off pack sales, stock must be zero, all packs must be empty, and open transactions using packs must be closed.',
    'containers_remaining': 'Some packs still have stock in them. Check those packs before you turn on pack sales.',
    'sealed_quantity': 'A sealed pack must contain the full amount set for its package type.',
    'capacity_exceeded': 'The amount entered is more than this pack can hold.',
    'expiry_required': 'Enter an expiry date for each pack or loose piece.',
    'count_mismatch': 'Your count must match the stock on hand shown above.',
    'package_required': 'Add at least one active pack before you turn on pack sales.',
}


def packaging_admin_errors(error):
    if hasattr(error, 'error_dict'):
        errors = [item for field_errors in error.error_dict.values() for item in field_errors]
    else:
        errors = error.error_list
    fallback = 'Your changes could not be saved. Check what you entered and try again.'
    return list(dict.fromkeys(PACKAGING_ADMIN_ERRORS.get(item.code, fallback) for item in errors))


class PhysicalCorrectionForm(forms.Form):
    request_key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid4)
    quantity = forms.DecimalField(max_digits=10, decimal_places=0, min_value=1, label='Physical quantity in base units')
    reason = forms.CharField(max_length=500, widget=forms.Textarea(attrs={'rows': 2}))
    category = forms.ChoiceField(choices=[('damaged', 'Damaged'), ('expired', 'Expired'), ('lost', 'Lost')])
    allocation = forms.ModelChoiceField(queryset=ContainerAllocation.objects.none(), label='Original sold physical piece')

    def __init__(self, *args, organization, invoice=None, **kwargs):
        super().__init__(*args, **kwargs)
        if invoice is not None:
            del self.fields['category']
            self.fields['allocation'].queryset = ContainerAllocation.objects.filter(tenant=organization,
                billing_line__document=invoice).select_related('container', 'product').order_by('pk')
            self.fields['allocation'].label_from_instance = lambda row: f'{row.product.name} / {row.container.label} / {row.base_quantity:g} base units sold'
        else:
            del self.fields['allocation']
        apply_tailwind(self)


def _style_packaging_fields(form):
    apply_tailwind(form)
    for field in form.fields.values():
        field.error_messages['required'] = 'Fill in this field.'
        if isinstance(field, forms.DecimalField):
            field.error_messages.update({
                'invalid': 'Enter a valid number.',
                'min_value': 'Enter %(limit_value)s or more.',
                'max_digits': 'Use no more than %(max)s digits.',
                'max_decimal_places': 'Use at most %(max)s decimal places.',
                'max_whole_digits': 'Use fewer digits before the decimal point.',
            })
            field.widget.attrs.pop('data-money-step', None)
            if field.decimal_places == 0 and not field.widget.is_hidden:
                field.widget.attrs['inputmode'] = 'numeric'


class PackagePriceForm(forms.Form):
    standard_price = forms.DecimalField(label='Standard price', max_digits=12, decimal_places=2, min_value=Decimal('0'))
    technician_price = forms.DecimalField(label='Technician price', required=False, max_digits=12, decimal_places=2, min_value=Decimal('0'))
    wholesale_price = forms.DecimalField(label='Wholesale price', required=False, max_digits=12, decimal_places=2, min_value=Decimal('0'))
    wholesale_min_packs = forms.IntegerField(
        label='Minimum packs for wholesale', required=False, min_value=1, max_value=9999999999,
        help_text='Count only this pack size. Leave blank to use the product minimum in stock units.',
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style_packaging_fields(self)


class PackageConfigurationForm(PackagePriceForm):
    unit = forms.ModelChoiceField(
        queryset=UnitOfMeasure.objects.none(), label='Package type', empty_label='Choose a package type',
        error_messages={'invalid_choice': 'Choose a package type from the list.'},
    )
    factor = forms.DecimalField(max_digits=10, decimal_places=0, min_value=1, label='Amount in one pack')

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['unit'].queryset = UnitOfMeasure.objects.filter(tenant=organization, is_active=True).order_by('name')
        # Keep the native picker and its mobile keyboard and screen-reader behavior.
        for attr in ('data-searchable-select', 'data-search-label', 'data-search-placeholder'):
            self.fields['unit'].widget.attrs.pop(attr, None)


class ActivationForm(forms.Form):
    request_key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid4)
    expected_quantity = forms.DecimalField(max_digits=16, decimal_places=6, widget=forms.HiddenInput)
    expected_average_cost = forms.DecimalField(max_digits=16, decimal_places=6, widget=forms.HiddenInput)
    expected_version = forms.IntegerField(widget=forms.HiddenInput)
    reason = forms.CharField(
        max_length=500, widget=forms.Textarea(attrs={'rows': 2}), label='Reason',
        error_messages={'max_length': 'Keep the reason to 500 characters or fewer.'},
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style_packaging_fields(self)


class CountedContainerForm(forms.Form):
    packaging = forms.TypedChoiceField(
        choices=(), coerce=int, empty_value=None, required=False, label='Package type',
        error_messages={'invalid_choice': 'Choose a pack from the list.'},
    )
    quantity = forms.DecimalField(max_digits=10, decimal_places=0, min_value=1, label='Amount counted')
    sealed = forms.BooleanField(required=False, label='Pack is sealed')
    supplier_identifier = forms.CharField(
        max_length=100, required=False, label='Supplier pack number',
        error_messages={'max_length': 'Use 100 characters or fewer.'},
    )
    expiry_date = forms.DateField(
        required=False, label='Expiry date',
        widget=forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
        error_messages={'invalid': 'Enter a valid date.'},
    )

    def __init__(self, *args, organization, product, packages=None, **kwargs):
        super().__init__(*args, **kwargs)
        packages = packages if packages is not None else ProductPackaging.objects.filter(tenant=organization, product=product,
            is_active=True, unit__is_active=True, unit__tenant=organization).select_related('unit').order_by('pk')
        self.fields['packaging'].choices = [('', 'Loose piece')] + [
            (row.pk, f'{row.unit.label} · {row.factor:g} {product.get_measure_unit_display()} · #{row.pk}') for row in packages
            if row.is_active and row.unit.is_active and row.unit.tenant_id == organization.pk]
        self.fields['expiry_date'].required = product.track_expiry
        _style_packaging_fields(self)


CountedContainers = formset_factory(CountedContainerForm, extra=1, max_num=2000, absolute_max=2000, validate_max=True, can_delete=True)
