# Explore InternetMS

Kifaru Connect is a fictional small ISP and IT retailer. The walkthrough uses generated customers, inventory and staff accounts in a local workspace. Amounts are examples in Tanzanian shillings.

## Walkthrough

| Scenario | Open | What to look for |
| --- | --- | --- |
| Monthly internet billing | Sign in as `demo-manager` → Customers → **Baobab Design Studio** | Customer, service and billing records sit together. Baobab has a paid invoice and a receipt. **Miale Market** has an open invoice. |
| Receive stock and prepare a sale | **Inventory → Purchases**, then **Stock** and **Carts** | Purchase **DEMO-PO-001** has five received products. The Indoor Access Point starts below its reorder level. Start a sale and add an item to see the product and cart workspace. |
| Technician review | Sign in as `demo-technician` → **Work Reports** | “Install fibre handoff” was approved. “Resolve intermittent Wi-Fi” awaits review. Sign in as `demo-manager` to see the review queue. |
| Compare the Sales workspace | Sign in as `demo-sales` | Compare the available navigation and stock-cost visibility with the manager account. |

![Point-of-sale workspace with sample networking equipment and a router in the cart](showcase/point-of-sale.png)

![Technician work reports on a mobile viewport with approval and review status shown as text](showcase/technician-mobile.png)

## Run locally

Use **Python 3.13** and Git. On a fresh checkout, create and activate a virtual environment with the commands for your operating system.

```bash
git clone https://github.com/dkalal/InternetMS.git
cd InternetMS
python3.13 -m venv .venv
source .venv/bin/activate
```

On Windows PowerShell, use `py -3.13 -m venv .venv` and `.\.venv\Scripts\Activate.ps1` after cloning and entering the repo. If script execution is unavailable, replace `python` below with `.\.venv\Scripts\python.exe`.

```sh
python -m pip install -r requirements.txt
python manage.py migrate --noinput --settings=internetservices.showcase_settings
python manage.py seed_showcase --settings=internetservices.showcase_settings
python manage.py runserver 127.0.0.1:8000 --noreload --settings=internetservices.showcase_settings
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/) and sign in with one of the generated passwords printed by the seed command. Keep the command output private. To switch roles, sign out or use a private browser window.

Showcase settings use a dedicated SQLite database and media directory under `.showcase/`, accept direct loopback requests, and discard outbound email. They ignore the ordinary environment and `.env`. The application UI loads Tailwind from a CDN and needs an internet connection for its full styling. Native PDF rendering also needs the [WeasyPrint system libraries](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html). The browser can use the printable HTML fallback if those libraries are unavailable.

Use this runtime locally or over screen share. Use a fresh checkout to repeat the walkthrough with new credentials. Keep the checkout local and use fictitious records during evaluation. For PostgreSQL and production configuration, follow the [development guide](development.md).

## Technical case study

| Engineering decision | Where to follow it |
| --- | --- |
| One modular Django deployment and a shared schema, with authenticated tenant membership establishing request scope | [Middleware](../users/middleware.py), [tenant-aware managers](../users/tenant_models.py), [architecture](architecture.md) |
| Server-side roles and tenant permissions, including audited platform support sessions | [Permission policy](../users/permissions.py), [role and work-report audit](multi_tenant_rbac_work_reports_audit.md) |
| Lock the purchase before posting confirmed stock and use the same transaction for an inventory payment and the related stock change | [Inventory service](../inventory/services.py), [billing service](../billing/services.py), [checkout regression tests](../inventory/tests_cart_checkout.py) |
| Keep technician payment acknowledgement and work-report review as auditable workflows | [Work-report service](../work_reports/services.py), [work-report models](../work_reports/models.py) |
| Exercise real PostgreSQL behavior, schema changes and browser flows in CI | [Django CI workflow](../.github/workflows/django-ci.yml) |

### Benchmark references

- [GitHub README guidance](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-readmes) informed the introduction and routes to evaluation and source.
- [ERPNext](https://github.com/frappe/erpnext#readme) and [Saleor Platform](https://github.com/saleor/saleor-platform#readme) demonstrate disposable evaluation setups and distinct routes for product exploration and technical setup.
- [Django's deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/), [OWASP multi-tenant security guidance](https://cheatsheetseries.owasp.org/cheatsheets/Multi_Tenant_Security_Cheat_Sheet.html) and [WCAG 2.2](https://www.w3.org/TR/WCAG22/) are reference points for deployment, access boundaries and accessibility.
