# InternetMS · JS Business Management System

InternetMS is a multi-tenant operations workspace for internet service providers and IT businesses. It brings customer subscriptions, billing, stock, point-of-sale and technician work reports into one Django application.

[Product walkthrough](docs/showcase.md#walkthrough) · [Run a local demo](docs/showcase.md#run-locally) · [Technical case study](docs/showcase.md#technical-case-study) · [Development](docs/development.md) · [GitHub profile](https://github.com/dkalal)

[![Django CI on main](https://github.com/dkalal/InternetMS/actions/workflows/django-ci.yml/badge.svg?branch=main)](https://github.com/dkalal/InternetMS/actions/workflows/django-ci.yml?query=branch%3Amain)

![InternetMS manager workspace with customer and billing summaries for the fictional Kifaru Connect tenant](docs/showcase/workspace.png)

## What teams can do

| Team | Workflow |
| --- | --- |
| Customer operations | Manage customer accounts, sites, service packages and monthly subscription billing. |
| Sales | Build a cart or quotation, issue invoices and record payments for receipts. |
| Inventory | Receive stock from suppliers, track movements and serials, and review stock levels. |
| Field operations | Submit technician work reports, review them and track payment acknowledgements. |

## What to inspect first

- **Tenant boundaries and permissions** — [Active organization middleware](users/middleware.py), [role permissions](users/permissions.py) and [architecture](docs/architecture.md).
- **Transactional workflows** — [stock receiving and checkout](inventory/services.py), [billing and subscription services](billing/services.py) and [technician report transitions](work_reports/services.py).
- **Verification** — [PostgreSQL CI and Chromium checks](.github/workflows/django-ci.yml), [inventory financial controls](inventory/tests_financial_controls.py) and [review and release workflow](CONTRIBUTING.md).

Python 3.13 · Django 5.2 LTS · PostgreSQL · Django REST Framework · Tailwind CSS · Docker · Playwright
