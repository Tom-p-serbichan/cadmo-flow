# CADMO FLOW

CADMO FLOW is a Django application for cardamom plantation and workforce management. It provides role-aware authentication, protected dashboards, worker and attendance management, salary payments, daily work assignments, and plantation plot records, with separate apps for future modules.

## Objectives

- Provide a secure starting point for plantation owners, supervisors, and workers.
- Keep account roles and application access enforced on the server.
- Prepare distinct Django apps for plantation operations without introducing unfinished workflows.
- Offer a responsive, agriculture-themed interface that can grow with the project.

## Technology stack

- Python and Django
- SQLite and Django ORM
- HTML5, CSS3, Bootstrap 5, and JavaScript
- Bootstrap Icons
- Pillow for validated worker profile-photo uploads
- Chart.js powers database-backed harvest and finance reports.
- OpenPyXL and ReportLab generate spreadsheet and PDF exports.

Bootstrap and Bootstrap Icons are loaded from their public CDNs.

## Project structure

```text
CADMO_FLOW/
├── accounts/       # Custom user model, roles, login/logout, account admin
├── attendance/     # Attendance marking, history, reports, and access controls
├── config/         # Django settings, root URLs, WSGI and ASGI
├── dashboard/      # Role-protected dashboards and access control
├── finance/        # Salary, dried-cardamom sales, expenses, and reports
├── drying/         # Machine-drying batches, yield analysis, and dried stock
├── harvest/        # Harvest records, reports, and unit-safe production charts
├── plantation/     # Plot records, fertilizer applications, and maintenance history
├── reports/        # Role-scoped operational analytics and CSV/XLSX/PDF exports
├── static/
│   ├── css/        # Shared agriculture-themed styles
│   └── js/         # Responsive navigation behavior
├── tasks/          # Daily work assignments, progress history, and role-scoped access
├── templates/      # Shared layout, dashboards, login and error pages
├── workers/        # Worker accounts, employment profiles, and access-scoped views
├── manage.py
└── requirements.txt
```

## Setup (Windows PowerShell)

Use Python 3.12 or newer with a Django-supported version.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If PowerShell prevents activation, allow scripts for the current terminal session with:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

## Database and admin account

Create and apply migrations, then create the initial admin account:

```powershell
python manage.py makemigrations
python manage.py migrate
python manage.py createsuperuser
```

The custom user model defaults new standard accounts to the Worker role and defaults a superuser to the Farmer role. The superuser password is entered interactively and stored using Django's password hashing. Accounts and role assignments can be managed through Django admin at `/admin/`.

The SQLite database is created as `db.sqlite3` in the project root. It is excluded from version control.

## Run and validate

```powershell
python manage.py check
python manage.py test
python manage.py runserver
```

Open `http://127.0.0.1:8000/` to sign in, or `http://127.0.0.1:8000/admin/` to use Django admin. After login, Farmer, Supervisor, and Worker accounts are redirected to their respective dashboards. Dashboard access is restricted server-side by role.

## Configuration and deployment

For local development, Django uses a development-only fallback secret key and `DEBUG=True`. Before deployment, set `DJANGO_DEBUG=False`, provide a strong `DJANGO_SECRET_KEY`, and set `DJANGO_ALLOWED_HOSTS` to a comma-separated list of valid host names. The application refuses to start with debug disabled if no secret key is provided.

Example PowerShell environment variables for a deployment shell:

```powershell
$env:DJANGO_DEBUG = "False"
$env:DJANGO_SECRET_KEY = "use-a-unique-secret-from-a-secure-secret-manager"
$env:DJANGO_ALLOWED_HOSTS = "example.com,www.example.com"
```

Do not commit production secrets.

## Worker management — Stage 2

- Farmers can create worker accounts and profiles, update employment details, search/filter records, assign active supervisors, and activate or deactivate worker access.
- Supervisors can view only their assigned workers; workers can view only their own profile. Daily wage is hidden from supervisor accounts.
- Worker profile photos are optional, size-limited, and served through an access-checked view rather than a public media URL.
- Worker IDs are stable display identifiers derived from the worker record's database ID. Worker accounts and profiles are linked one-to-one; profile deletion is disabled in Django admin.
- Worker task history is linked to their assigned work records.
- `python manage.py makemigrations` creates future model migrations; `python manage.py migrate` applies them.
- Stage 1 authentication, dashboards, and role-based protections remain in place.

## Attendance management — Stage 3

- Attendance records reference existing Worker profiles, record the marking user, and enforce a database-level unique constraint per worker and date.
- Farmers can mark and edit attendance for all active workers and delete records after a confirmation step. Supervisors can mark and edit only their assigned workers. Workers can view only their own history.
- Bulk marking validates every worker/status row on the server and updates existing records for that day instead of creating duplicates.
- Attendance summaries and worker/month reports use stored records. Present is 1 working day, Half Day is 0.5, and Absent is 0.
- History supports date, worker, status, and month filters. Monthly reports are Farmer-only and can be printed from the browser.
- No attendance demo records are created; empty states are shown until records are entered.
- `attendance.0001_initial` adds the attendance table and uniqueness constraint.

## Salary and payment management — Stage 4

- Salary statements snapshot each active worker's daily wage and attendance totals for one month. A database uniqueness constraint prevents duplicate worker/month statements.
- Earned wages use present days plus half of the daily wage for each half day. Additional payments are added; deductions and advances are subtracted. Currency uses Decimal fields and is rounded to two decimal places.
- Statements are created once and are not silently recalculated on a repeat request. Generating a statement does not record a payment or mark the statement paid.
- Farmers can record cash, bank transfer, or UPI payments, including partial payments. Payments run in a database transaction and cannot exceed the remaining balance. Paid/partial/pending status is derived from the payment ledger.
- Stage 4 initially included worker self-service salary views. Stage 8 supersedes that access: workers and supervisors cannot access salary statements or financial administration; only Farmers can view the salary ledger.
- `finance.0001_initial` adds salary statements, payment records, money constraints, and worker/month uniqueness.

## Daily work management — Stage 5

- Work assignments use existing Worker and User records. Each task has a generated `TSK-` display ID, activity, dates, priority, status, instructions, estimated duration, optional assigned supervisor, and multiple workers.
- Default activity types include cardamom harvesting, weeding, fertilizer application, plant maintenance, pruning, cleaning, irrigation, soil preparation, and other. Tasks can be linked to active plantation plots.
- Farmers can create, edit, reassign, cancel, search, and filter tasks. Supervisors can create tasks for their assigned workers and update progress on tasks assigned to them. Workers can view and update only their own assignments.
- Workers may submit progress notes and completion requests. A completion request does not complete the task; an authorized Supervisor or Farmer records the verified status change.
- Status changes, assignment changes, progress updates, and completion requests are recorded with actor and timestamp. Completed and cancelled tasks are terminal. Overdue is calculated from deadline and status; it does not overwrite the task status.
- Task details display existing attendance, if recorded, for the task start date. Work assignments do not create or modify attendance or salary records.
- `tasks.0001_initial` adds work tasks, unique task-worker assignments, and task activity history.

## Plantation management — Stage 6

- Farmers can create, edit, search, activate, and deactivate plots. Plot IDs use a generated `PLT-` display code. Plot area must be positive, and a planting date or planting year is required.
- Plot records include area, soil type, cardamom variety, planting details, approximate plant count, description, status, and notes. Inactive plots are excluded from new task and plantation-record forms.
- Farmers can record and edit fertilizer applications with quantity, unit, category, method, application date, user, optional cost, and remarks. Supervisors can record applications only for plots linked to tasks assigned to them. Usage summaries are grouped by unit rather than combining unlike units.
- Farmers manage maintenance records; Farmers and Supervisors can record activities for plots in their scope. Records may include workers, cost, remarks, and a task for the same plot. Supervisor plot access is derived from tasks assigned to them.
- Plantation overview and plot pages display database-backed totals, plot-wise activity counts, recent maintenance, fertilizer history, and related work. Plot detail pages also show recorded harvest totals, history, latest harvest date, and monthly production by unit.
- Task details now show their linked plot and basic plot details. Only active plots are available for new assignments; existing tasks keep their link if a plot is later deactivated.
- `plantation.0001_initial` adds plots, fertilizer applications, and maintenance activities. `tasks.0002_worktask_plot` connects work assignments to plots.

## Harvest management — Stage 7

- Harvest records reference an existing plot, the recording user, an optional responsible Supervisor, multiple existing workers, and an optional existing cardamom-harvesting task on the same plot. Generated display IDs use the `HRV-` prefix.
- Harvest quantity is a positive Decimal value with a stored unit (grams, kilograms, tonnes, or bags). Totals and charts are grouped by unit; unlike units are never added together or converted.
- Farmers can view, create, edit, and delete all harvest records. Supervisors can view records for plots linked to their assigned tasks, create records for those plots, and edit only records they created. Workers cannot access harvest administration.
- Workers linked to a harvest can view its basic production details from a task assigned to them, only when they are also linked to that harvest record. Harvest entries do not create attendance or update salaries.
- Harvest history supports text search, date range, plot, month, and year filters. Reports include actual all-time, today, and current-month summaries, monthly and plot-wise totals, daily trends, and selected-period comparisons. Chart series identify the unit and never combine unlike units.
- `harvest.0001_initial` adds harvest records and their relationships to plots, workers, users, and tasks. `harvest.0002` adds database checks for positive quantity, valid units, and a required quality/grade.

## Machine drying and dried-cardamom sales — Stage 7.5

- Each harvest can have one drying batch. The batch snapshots the harvest's full fresh quantity and unit; the snapshot cannot be edited later. Batch progress uses Not Started, In Progress, and Completed states, with required times and final dried weight for completion.
- Weight/yield calculations use Decimal arithmetic and normalize grams, kilograms, and tonnes to grams. Bag-measured harvests cannot enter drying until an actual weight conversion is recorded; no bag weight or drying ratio is assumed.
- Completed batches report fresh input, dried output, weight loss, yield percentage, sold quantity, and remaining stock. A completed output cannot be edited below already-sold stock, and completed batches cannot be reopened.
- Farmers have full drying and sale access. Supervisors can view and record batches only for plots in their assigned-task scope and may edit only the batches they recorded. Workers cannot access drying administration. Sales and sale revenue are Farmer-only; supervisors and workers receive a server-side 403.
- Sale quantities are stored in grams or kilograms and checked against available dried stock inside a database transaction. Every sale, including unpaid and partially paid sales, reserves stock. A sale's total is quantity (converted to kilograms) multiplied by price per kilogram; receipts cannot exceed that calculated total. Deleting a sale releases its stock.
- Drying reports use actual batch data and show monthly input/output in kilograms, daily weight loss in kilograms, and weighted monthly yield percentages. Finance preserves the existing salary dashboard and adds dried-sales income, received amount, outstanding balance, and recent sales.
- Harvest details link to the drying batch and show current yield and stock. Harvest records with an attached drying batch cannot be deleted. Drying batches with linked sales cannot be deleted.
- The repository and existing SQLite database had no prior drying or cardamom-sale tables or records. `drying.0001_initial` and `finance.0002_cardamomsale` add the new schema without rewriting or interpreting historical sales.
- Validation run for this stage: `python manage.py check`, `python manage.py migrate`, `python manage.py makemigrations --check --dry-run`, focused drying/finance tests, and the full Django test suite.

## Expenses and financial reporting — Stage 8

- The Farmer-only Finance Management area combines existing `CardamomSale`, `SalaryStatement`, and salary `Payment` records with a new manual-expense ledger. Existing salary and sales records are reused rather than copied into another ledger.
- Manual expenses include category, date, title, amount, amount paid, payment method, optional vendor, plot, receipt, and remarks. Decimal amounts must be positive, amount paid cannot exceed the obligation, and future expense dates are rejected. Receipt uploads are limited to 5 MB, PDF/JPG/JPEG/PNG extensions, and matching file signatures; receipt downloads use a Farmer-only view.
- Financial dashboard and reports support preset or custom date ranges and derive sales revenue, actual customer receipts, outstanding customer balances, manual and salary expenses, paid expenses, pending balances, net profit, and available dried stock from database records. Six Chart.js charts display monthly revenue/expenses, profit/loss, expense categories, sales, customer payment status, and expense payment status.
- Transaction history combines actual sale receipts, recorded manual-expense payments, and existing salary payment rows. Salary obligations are included in expenses but are not duplicated as cash transactions. Manual expenses use the expense date for date-range reporting because the existing manual-expense ledger stores an aggregate paid amount rather than a separate payment ledger.
- Workers and Supervisors receive server-side 403 responses for financial administration and salary records. Worker salary details were removed from the Worker dashboard to match the Stage 8 access rule.
- `finance.0003_cardamomsale_buyer_contact_and_more` adds optional buyer contact, sale payment method/remarks, and the manual-expense table with money constraints.
- Validation completed: `python manage.py migrate`, `python manage.py check`, `python manage.py makemigrations --check --dry-run`, all finance tests, and the full Django suite (126 tests passed before Stage 9).

## Reports and analytics — Stage 9

- The Reports & Analytics area provides date-filtered overview, harvest, drying, workforce, plantation, dried stock/sales, and financial reports. Figures and tables are built from existing Django ORM records; it introduces no duplicate business ledgers or demo data.
- Harvest quantities remain grouped by their stored unit. Drying and sale quantities use the existing gram-based conversion helpers; bags are never assigned an assumed weight. Financial summaries reuse the Stage 8 finance calculation and show profit separately from receipts and payments.
- Farmers can view all report categories. Supervisors see report data only for plots, workers, tasks, harvests, and drying records already within their assigned scope; financial and sales reports are Farmer-only. Worker accounts receive a backend 403 for reporting endpoints.
- Reports can be exported using the same filters as the page in CSV, Excel (`openpyxl`), or PDF (`reportlab`). Export cells are guarded against spreadsheet-formula injection.
- Charts use Chart.js and the selected report's actual records. `reports` does not require migrations because it adds no models.
- Validation completed: `python manage.py check`, `python manage.py makemigrations --check --dry-run` (no model changes), focused reports tests (8 passed), and full Django suite (134 passed).

## Remaining stages

Predictions, custom activity-type administration, and notifications are not implemented yet. They can be added in future stages without replacing the existing ledgers.
