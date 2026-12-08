from datetime import date, timedelta
from decimal import Decimal
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from attendance.models import Attendance
from drying.models import DryingRecord, DryingStatus
from harvest.models import HarvestRecord
from plantation.models import Plot
from workers.models import Worker

from .forms import ManualExpenseForm
from .models import (
    CardamomSale,
    ManualExpense,
    Payment,
    SalaryStatement,
)


User = get_user_model()
SALARY_MONTH = date(2026, 3, 1)


class SalaryManagementTests(TestCase):
    def setUp(self):
        self.farmer = User.objects.create_user(
            username="farmer",
            password="Secure-test-password-2026",
            role=User.Role.FARMER,
        )
        self.supervisor = User.objects.create_user(
            username="supervisor",
            password="Secure-test-password-2026",
            role=User.Role.SUPERVISOR,
        )
        self.worker_user = User.objects.create_user(
            username="worker-one",
            first_name="Asha",
            last_name="Rai",
            password="Secure-test-password-2026",
            role=User.Role.WORKER,
        )
        self.worker = Worker.objects.create(
            user=self.worker_user,
            phone_number="9876543210",
            daily_wage=Decimal("1000.00"),
            assigned_supervisor=self.supervisor,
        )
        self.other_worker_user = User.objects.create_user(
            username="worker-two",
            password="Secure-test-password-2026",
            role=User.Role.WORKER,
        )
        self.other_worker = Worker.objects.create(
            user=self.other_worker_user,
            phone_number="9876543211",
            daily_wage=Decimal("800.00"),
            assigned_supervisor=self.supervisor,
        )

    def add_attendance(self, worker, status, day):
        return Attendance.objects.create(
            worker=worker,
            attendance_date=date(2026, 3, day),
            status=status,
            created_by=self.farmer,
        )

    def create_statement(
        self,
        worker=None,
        payable_attendance_days=5,
        daily_wage=Decimal("100.00"),
        **overrides,
    ):
        worker = worker or self.worker
        defaults = {
            "worker": worker,
            "salary_month": SALARY_MONTH,
            "daily_wage": daily_wage,
            "present_days": payable_attendance_days,
            "half_days": 0,
            "absent_days": 0,
            "additional_payments": Decimal("0.00"),
            "deductions": Decimal("0.00"),
            "advances": Decimal("0.00"),
            "created_by": self.farmer,
        }
        defaults.update(overrides)
        return SalaryStatement.objects.create(**defaults)

    def salary_payload(self, workers=None, adjustments=None):
        workers = workers or [self.worker, self.other_worker]
        adjustments = adjustments or [{} for _ in workers]
        payload = {
            "month": "2026-03",
            "salary-TOTAL_FORMS": str(len(workers)),
            "salary-INITIAL_FORMS": str(len(workers)),
            "salary-MIN_NUM_FORMS": "0",
            "salary-MAX_NUM_FORMS": "1000",
        }
        for index, (worker, adjustment) in enumerate(zip(workers, adjustments)):
            payload[f"salary-{index}-worker_id"] = str(worker.pk)
            payload[f"salary-{index}-additional_payments"] = str(
                adjustment.get("additional_payments", "0.00")
            )
            payload[f"salary-{index}-deductions"] = str(
                adjustment.get("deductions", "0.00")
            )
            payload[f"salary-{index}-advances"] = str(
                adjustment.get("advances", "0.00")
            )
        return payload

    def test_salary_formula_includes_full_half_day_additional_deduction_and_advance(self):
        statement = self.create_statement(
            payable_attendance_days=2,
            daily_wage=Decimal("1000.00"),
            half_days=1,
            absent_days=1,
            additional_payments=Decimal("100.00"),
            deductions=Decimal("50.00"),
            advances=Decimal("200.00"),
        )

        self.assertEqual(statement.earned_wage, Decimal("2500.00"))
        self.assertEqual(statement.total_working_days, Decimal("2.5"))
        self.assertEqual(statement.payable_amount, Decimal("2350.00"))

    def test_half_day_wage_rounds_to_currency_precision(self):
        statement = self.create_statement(
            payable_attendance_days=0,
            daily_wage=Decimal("1.01"),
            half_days=1,
        )

        self.assertEqual(statement.earned_wage, Decimal("0.51"))

    def test_monthly_generation_uses_saved_attendance_and_worker_wage(self):
        self.add_attendance(self.worker, Attendance.Status.PRESENT, 1)
        self.add_attendance(self.worker, Attendance.Status.PRESENT, 2)
        self.add_attendance(self.worker, Attendance.Status.HALF_DAY, 3)
        self.add_attendance(self.worker, Attendance.Status.ABSENT, 4)
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("finance:monthly_salary"),
            self.salary_payload(
                adjustments=[
                    {
                        "additional_payments": "100.00",
                        "deductions": "50.00",
                        "advances": "25.00",
                    },
                    {},
                ]
            ),
        )

        statement = SalaryStatement.objects.get(worker=self.worker)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(statement.daily_wage, Decimal("1000.00"))
        self.assertEqual(statement.present_days, 2)
        self.assertEqual(statement.half_days, 1)
        self.assertEqual(statement.absent_days, 1)
        self.assertEqual(statement.earned_wage, Decimal("2500.00"))
        self.assertEqual(statement.payable_amount, Decimal("2525.00"))
        self.assertEqual(statement.payment_status, SalaryStatement.PaymentStatus.PENDING)
        self.assertEqual(statement.amount_paid, Decimal("0.00"))

    def test_monthly_salary_page_previews_active_workers(self):
        self.add_attendance(self.worker, Attendance.Status.PRESENT, 1)
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("finance:monthly_salary"),
            {"month": "2026-03"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["salary_rows"]), 2)
        self.assertContains(response, "Asha Rai")
        self.assertContains(response, "Present")
        self.assertFalse(SalaryStatement.objects.exists())

    def test_duplicate_monthly_generation_leaves_existing_statement_unchanged(self):
        self.add_attendance(self.worker, Attendance.Status.PRESENT, 1)
        self.client.force_login(self.farmer)
        self.client.post(
            reverse("finance:monthly_salary"),
            self.salary_payload(),
        )
        statement = SalaryStatement.objects.get(worker=self.worker)
        original_payable = statement.payable_amount

        response = self.client.post(
            reverse("finance:monthly_salary"),
            self.salary_payload(
                adjustments=[
                    {"additional_payments": "900.00"},
                    {},
                ]
            ),
        )

        statement.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(SalaryStatement.objects.filter(worker=self.worker).count(), 1)
        self.assertEqual(statement.payable_amount, original_payable)

    def test_database_constraint_prevents_duplicate_worker_month(self):
        self.create_statement()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_statement()

    def test_database_constraint_prevents_duplicate_worker_month(self):
        self.create_statement()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_statement()

    def test_invalid_adjustments_and_negative_payable_are_rejected(self):
        self.add_attendance(self.worker, Attendance.Status.PRESENT, 1)
        self.client.force_login(self.farmer)

        negative_amount = self.client.post(
            reverse("finance:monthly_salary"),
            self.salary_payload(
                adjustments=[
                    {"deductions": "5000.00"},
                    {},
                ]
            ),
        )
        negative_adjustment = self.client.post(
            reverse("finance:monthly_salary"),
            self.salary_payload(
                adjustments=[
                    {"advances": "-1.00"},
                    {},
                ]
            ),
        )

        self.assertEqual(negative_amount.status_code, 200)
        self.assertEqual(negative_adjustment.status_code, 200)
        self.assertFalse(SalaryStatement.objects.exists())

    def test_payment_can_be_partial_then_fully_pay_statement(self):
        statement = self.create_statement()
        self.client.force_login(self.farmer)
        payment_url = reverse("finance:record_payment", args=(statement.pk,))

        partial_response = self.client.post(
            payment_url,
            {
                "amount": "200.00",
                "payment_date": "2026-03-20",
                "method": Payment.Method.CASH,
                "reference": "First instalment",
            },
        )
        statement.refresh_from_db()
        self.assertEqual(partial_response.status_code, 302)
        self.assertEqual(statement.amount_paid, Decimal("200.00"))
        self.assertEqual(statement.remaining_balance, Decimal("300.00"))
        self.assertEqual(statement.payment_status, SalaryStatement.PaymentStatus.PARTIAL)

        full_response = self.client.post(
            payment_url,
            {
                "amount": "300.00",
                "payment_date": "2026-03-25",
                "method": Payment.Method.UPI,
                "reference": "Final instalment",
            },
        )
        statement.refresh_from_db()
        self.assertEqual(full_response.status_code, 302)
        self.assertEqual(statement.amount_paid, Decimal("500.00"))
        self.assertEqual(statement.remaining_balance, Decimal("0.00"))
        self.assertEqual(statement.payment_status, SalaryStatement.PaymentStatus.PAID)
        self.assertEqual(statement.payments.count(), 2)

    def test_payment_over_balance_is_rejected(self):
        statement = self.create_statement()
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("finance:record_payment", args=(statement.pk,)),
            {
                "amount": "500.01",
                "payment_date": "2026-03-20",
                "method": Payment.Method.BANK_TRANSFER,
                "reference": "",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["form"].errors["amount"][0], "Payment cannot exceed the outstanding balance of 500.00.")
        self.assertFalse(Payment.objects.exists())

    def test_zero_payable_salary_cannot_be_marked_paid_with_zero_payment(self):
        statement = self.create_statement(payable_attendance_days=0)
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("finance:record_payment", args=(statement.pk,)),
            {
                "amount": "0.00",
                "payment_date": "2026-03-20",
                "method": Payment.Method.CASH,
                "reference": "",
            },
        )

        statement.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(statement.payment_status, SalaryStatement.PaymentStatus.NO_PAYABLE)
        self.assertFalse(Payment.objects.exists())

    def test_salary_dashboard_uses_statement_and_payment_totals(self):
        statement = self.create_statement()
        self.create_statement(
            worker=self.other_worker,
            payable_attendance_days=0,
            daily_wage=Decimal("1.01"),
            half_days=1,
        )
        Payment.objects.create(
            salary_statement=statement,
            amount=Decimal("125.00"),
            payment_date=date(2026, 3, 20),
            method=Payment.Method.CASH,
            recorded_by=self.farmer,
        )
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("finance:salary_dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_payable"], Decimal("500.51"))
        self.assertEqual(response.context["total_paid"], Decimal("125.00"))
        self.assertEqual(response.context["total_pending"], Decimal("375.51"))
        self.assertEqual(response.context["workers_awaiting_payment"], 2)

    def test_worker_cannot_access_salary_records_or_finance_pages(self):
        own_statement = self.create_statement()
        Payment.objects.create(
            salary_statement=own_statement,
            amount=Decimal("100.00"),
            payment_date=date(2026, 3, 20),
            method=Payment.Method.UPI,
            reference="Personal payment",
            recorded_by=self.farmer,
        )
        self.client.force_login(self.worker_user)

        protected_pages = (
            reverse("finance:worker_salary"),
            reverse("finance:salary_statement", args=(own_statement.pk,)),
            reverse("finance:dashboard"),
            reverse("finance:sales"),
            reverse("finance:expenses"),
            reverse("finance:transactions"),
            reverse("finance:reports"),
        )
        for path in protected_pages:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 403)

    def test_worker_dashboard_does_not_expose_salary_information(self):
        current_month = timezone.localdate().replace(day=1)
        self.create_statement(
            salary_month=current_month,
            payable_attendance_days=2,
        )
        self.client.force_login(self.worker_user)

        response = self.client.get(reverse("dashboard:worker"))

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("salary_statement", response.context)
        self.assertNotContains(response, "Final payable")

    def test_only_farmer_can_access_salary_administration_or_record_payments(self):
        statement = self.create_statement()
        for user in (self.supervisor, self.worker_user):
            with self.subTest(role=user.role):
                self.client.force_login(user)
                self.assertEqual(
                    self.client.get(reverse("finance:salary_dashboard")).status_code,
                    403,
                )
                self.assertEqual(
                    self.client.get(reverse("finance:monthly_salary")).status_code,
                    403,
                )
                self.assertEqual(
                    self.client.post(
                        reverse("finance:record_payment", args=(statement.pk,)),
                        {
                            "amount": "25.00",
                            "payment_date": "2026-03-20",
                            "method": Payment.Method.CASH,
                            "reference": "",
                        },
                    ).status_code,
                    403,
                )
        self.assertFalse(Payment.objects.exists())

    def test_staff_supervisor_cannot_bypass_salary_permissions_in_admin(self):
        self.supervisor.is_staff = True
        self.supervisor.save(update_fields=("is_staff",))
        self.client.force_login(self.supervisor)

        response = self.client.get(
            reverse("admin:finance_salarystatement_changelist")
        )

        self.assertEqual(response.status_code, 403)


class CardamomSalesTests(TestCase):
    def setUp(self):
        self.farmer = User.objects.create_user(
            username="sales-farmer",
            password="Secure-test-password-2026",
            role=User.Role.FARMER,
        )
        self.supervisor = User.objects.create_user(
            username="sales-supervisor",
            password="Secure-test-password-2026",
            role=User.Role.SUPERVISOR,
        )
        self.worker_user = User.objects.create_user(
            username="sales-worker",
            password="Secure-test-password-2026",
            role=User.Role.WORKER,
        )
        today = timezone.localdate()
        plot = Plot.objects.create(
            name="Sales plot",
            area_acres=Decimal("1.00"),
            soil_type="Laterite",
            cardamom_variety="Green Gold",
            planting_year=today.year - 2,
            created_by=self.farmer,
        )
        harvest = HarvestRecord.objects.create(
            harvest_date=today,
            plot=plot,
            quantity=Decimal("10.000"),
            quantity_unit=HarvestRecord.QuantityUnit.KILOGRAM,
            quality_grade="Grade A",
            recorded_by=self.farmer,
        )
        now = timezone.now()
        self.drying = DryingRecord(
            harvest_record=harvest,
            fresh_quantity=Decimal("10.000"),
            fresh_quantity_unit=HarvestRecord.QuantityUnit.KILOGRAM,
            drying_method=DryingRecord.Method.MACHINE,
            status=DryingStatus.COMPLETED,
            started_at=now - timedelta(hours=2),
            completed_at=now - timedelta(hours=1),
            dried_quantity=Decimal("5.000"),
            dried_quantity_unit="kg",
            recorded_by=self.farmer,
        )
        self.drying.full_clean()
        self.drying.save()

    def sale_payload(self, **overrides):
        payload = {
            "drying_record": str(self.drying.pk),
            "sale_date": timezone.localdate().isoformat(),
            "buyer_name": "Cardamom Co-op",
            "quantity_sold": "1.500",
            "quantity_unit": "kg",
            "price_per_kg": "200.00",
            "amount_received": "100.00",
            "payment_method": CardamomSale.PaymentMethod.CASH,
            "reference": "Invoice 23",
        }
        payload.update(overrides)
        return payload

    def test_sale_records_kg_value_partial_receipt_and_reserves_stock(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("finance:sale_create"),
            self.sale_payload(),
        )

        sale = CardamomSale.objects.get()
        self.drying.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(sale.quantity_sold_grams, Decimal("1500.000"))
        self.assertEqual(sale.total_amount, Decimal("300.00"))
        self.assertEqual(sale.balance_due, Decimal("200.00"))
        self.assertEqual(sale.payment_status, "Partially paid")
        self.assertEqual(self.drying.available_quantity_grams, Decimal("3500.000"))

    def test_overstock_and_receipt_above_total_are_rejected(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("finance:sale_create"),
            self.sale_payload(
                quantity_sold="5.001",
                amount_received="0.00",
            ),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(CardamomSale.objects.exists())

        response = self.client.post(
            reverse("finance:sale_create"),
            self.sale_payload(amount_received="301.00"),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(CardamomSale.objects.exists())

    def test_full_payment_status_and_zero_available_stock(self):
        self.client.force_login(self.farmer)
        response = self.client.post(
            reverse("finance:sale_create"),
            self.sale_payload(
                quantity_sold="5.000",
                amount_received="1000.00",
            ),
        )
        sale = CardamomSale.objects.get()
        self.drying.refresh_from_db()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(sale.payment_status, "Paid")
        self.assertEqual(sale.balance_due, Decimal("0.00"))
        self.assertEqual(self.drying.available_quantity_grams, Decimal("0.000"))

    def test_editing_sale_updates_reserved_dried_stock(self):
        sale = CardamomSale.objects.create(
            drying_record=self.drying,
            sale_date=timezone.localdate(),
            buyer_name="Local buyer",
            quantity_sold=Decimal("2.000"),
            quantity_unit="kg",
            price_per_kg=Decimal("100.00"),
            amount_received=Decimal("0.00"),
            recorded_by=self.farmer,
        )
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("finance:sale_update", args=[sale.pk]),
            self.sale_payload(quantity_sold="3.000"),
        )

        sale.refresh_from_db()
        self.drying.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(sale.quantity_sold_grams, Decimal("3000.000"))
        self.assertEqual(self.drying.available_quantity_grams, Decimal("2000.000"))

    def test_deleting_sale_releases_stock(self):
        sale = CardamomSale.objects.create(
            drying_record=self.drying,
            sale_date=timezone.localdate(),
            buyer_name="Local buyer",
            quantity_sold=Decimal("2.000"),
            quantity_unit="kg",
            price_per_kg=Decimal("100.00"),
            amount_received=Decimal("0.00"),
            recorded_by=self.farmer,
        )
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("finance:sale_delete", args=[sale.pk]),
            {"confirm": "yes"},
        )

        self.drying.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertFalse(CardamomSale.objects.exists())
        self.assertEqual(self.drying.available_quantity_grams, Decimal("5000.000"))

    def test_sales_are_farmer_only_and_dashboard_income_is_database_backed(self):
        sale = CardamomSale.objects.create(
            drying_record=self.drying,
            sale_date=timezone.localdate(),
            buyer_name="Local buyer",
            quantity_sold=Decimal("1.000"),
            quantity_unit="kg",
            price_per_kg=Decimal("250.00"),
            amount_received=Decimal("100.00"),
            recorded_by=self.farmer,
        )
        self.client.force_login(self.farmer)
        response = self.client.get(reverse("finance:salary_dashboard"))
        self.assertEqual(response.context["sales_income"], Decimal("250.00"))
        self.assertEqual(response.context["sales_received"], Decimal("100.00"))
        self.assertEqual(response.context["sales_outstanding"], Decimal("150.00"))

        for user in (self.supervisor, self.worker_user):
            with self.subTest(role=user.role):
                self.client.force_login(user)
                self.assertEqual(
                    self.client.get(reverse("finance:sales")).status_code,
                    403,
                )
                self.assertEqual(
                    self.client.post(
                        reverse("finance:sale_create"),
                        self.sale_payload(),
                    ).status_code,
                    403,
                )

    def test_sales_can_only_be_created_from_completed_batches(self):
        self.drying.status = DryingStatus.IN_PROGRESS
        self.drying.completed_at = None
        self.drying.dried_quantity = None
        self.drying.save(update_fields=("status", "completed_at", "dried_quantity"))
        self.client.force_login(self.farmer)
        response = self.client.get(reverse("finance:sale_create"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, self.drying.drying_code)
        self.assertFalse(CardamomSale.objects.exists())

        response = self.client.post(
            reverse("finance:sale_create"),
            self.sale_payload(),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(CardamomSale.objects.exists())

    def test_sales_ledger_create_edit_and_delete_confirmation_pages_render(self):
        sale = CardamomSale.objects.create(
            drying_record=self.drying,
            sale_date=timezone.localdate(),
            buyer_name="Local buyer",
            quantity_sold=Decimal("1.000"),
            quantity_unit="kg",
            price_per_kg=Decimal("100.00"),
            amount_received=Decimal("0.00"),
            recorded_by=self.farmer,
        )
        self.client.force_login(self.farmer)

        sales_list = self.client.get(
            reverse("finance:sales"),
            {"search": sale.sale_code},
        )
        pages = (
            sales_list,
            self.client.get(reverse("finance:sale_create")),
            self.client.get(reverse("finance:sale_detail", args=[sale.pk])),
            self.client.get(reverse("finance:sale_update", args=[sale.pk])),
            self.client.get(reverse("finance:sale_delete", args=[sale.pk])),
        )

        self.assertEqual([page.status_code for page in pages], [200] * 5)
        self.assertEqual(sales_list.context["page_obj"].paginator.count, 1)


class ManualExpenseTests(TestCase):
    def setUp(self):
        self.farmer = User.objects.create_user(
            username="expense-farmer",
            password="Secure-test-password-2026",
            role=User.Role.FARMER,
        )
        self.supervisor = User.objects.create_user(
            username="expense-supervisor",
            password="Secure-test-password-2026",
            role=User.Role.SUPERVISOR,
        )
        self.worker = User.objects.create_user(
            username="expense-worker",
            password="Secure-test-password-2026",
            role=User.Role.WORKER,
        )
        today = timezone.localdate()
        self.plot = Plot.objects.create(
            name="Expense plot",
            area_acres=Decimal("1.50"),
            soil_type="Laterite",
            cardamom_variety="Green Gold",
            planting_year=today.year - 1,
            created_by=self.farmer,
        )
        self.today = today

    def expense_payload(self, **overrides):
        payload = {
            "expense_date": self.today.isoformat(),
            "category": ManualExpense.Category.FERTILIZER,
            "title": "Organic fertilizer",
            "description": "Applied to the north plot.",
            "amount": "500.00",
            "amount_paid": "200.00",
            "payment_method": ManualExpense.PaymentMethod.UPI,
            "vendor_name": "Green Supplies",
            "plot": str(self.plot.pk),
            "remarks": "Partial payment.",
        }
        payload.update(overrides)
        return payload

    def create_expense(self, **overrides):
        payload = {
            "expense_date": self.today,
            "category": ManualExpense.Category.FERTILIZER,
            "title": "Fertilizer purchase",
            "description": "",
            "amount": Decimal("500.00"),
            "amount_paid": Decimal("200.00"),
            "payment_method": ManualExpense.PaymentMethod.CASH,
            "vendor_name": "Green Supplies",
            "plot": self.plot,
            "created_by": self.farmer,
        }
        payload.update(overrides)
        expense = ManualExpense(**payload)
        expense.full_clean()
        expense.save()
        return expense

    def test_create_expense_calculates_balance_and_payment_status(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("finance:expense_create"),
            self.expense_payload(),
        )

        expense = ManualExpense.objects.get()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(expense.expense_code, "EXP-000001")
        self.assertEqual(expense.outstanding_amount, Decimal("300.00"))
        self.assertEqual(expense.payment_status, "partial")
        self.assertEqual(expense.payment_status_label, "Partially Paid")

    def test_expense_can_be_updated_and_deleted_by_farmer(self):
        expense = self.create_expense()
        self.client.force_login(self.farmer)

        updated = self.client.post(
            reverse("finance:expense_update", args=[expense.pk]),
            self.expense_payload(title="Updated fertilizer expense"),
        )
        expense.refresh_from_db()
        self.assertEqual(updated.status_code, 302)
        self.assertEqual(expense.title, "Updated fertilizer expense")

        deleted = self.client.post(
            reverse("finance:expense_delete", args=[expense.pk]),
            {"confirm": "yes"},
        )
        self.assertEqual(deleted.status_code, 302)
        self.assertFalse(ManualExpense.objects.filter(pk=expense.pk).exists())

    def test_expense_validation_rejects_nonpositive_total_and_overpayment(self):
        self.client.force_login(self.farmer)
        for overrides in (
            {"amount": "0.00"},
            {"amount": "-1.00"},
            {"amount_paid": "-0.01"},
            {"amount_paid": "500.01"},
        ):
            with self.subTest(overrides=overrides):
                response = self.client.post(
                    reverse("finance:expense_create"),
                    self.expense_payload(**overrides),
                )
                self.assertEqual(response.status_code, 200)
                self.assertFalse(ManualExpense.objects.exists())

    def test_expense_filter_supports_category_and_date_range(self):
        matching = self.create_expense()
        self.create_expense(
            category=ManualExpense.Category.EQUIPMENT,
            title="Equipment",
        )
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("finance:expenses"),
            {
                "category": ManualExpense.Category.FERTILIZER,
                "date_from": self.today.isoformat(),
                "date_to": self.today.isoformat(),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            list(response.context["page_obj"].object_list),
            [matching],
        )

    def test_receipt_type_signature_and_size_are_validated(self):
        data = self.expense_payload()
        invalid_receipt = SimpleUploadedFile(
            "receipt.pdf",
            b"not a pdf document",
            content_type="application/pdf",
        )
        invalid_form = ManualExpenseForm(
            data=data,
            files={"receipt": invalid_receipt},
        )
        self.assertFalse(invalid_form.is_valid())

        valid_receipt = SimpleUploadedFile(
            "receipt.pdf",
            b"%PDF-1.4\nreceipt",
            content_type="application/pdf",
        )
        valid_form = ManualExpenseForm(
            data=data,
            files={"receipt": valid_receipt},
        )
        self.assertTrue(valid_form.is_valid(), valid_form.errors)

        large_receipt = SimpleUploadedFile(
            "receipt.pdf",
            b"%PDF-1.4\n" + b"x" * (5 * 1024 * 1024),
            content_type="application/pdf",
        )
        large_form = ManualExpenseForm(
            data=data,
            files={"receipt": large_receipt},
        )
        self.assertFalse(large_form.is_valid())

    def test_expense_pages_and_receipt_route_are_farmer_only(self):
        expense = self.create_expense()
        self.client.force_login(self.farmer)
        pages = (
            self.client.get(reverse("finance:expenses")),
            self.client.get(reverse("finance:expense_create")),
            self.client.get(
                reverse("finance:expense_detail", args=[expense.pk])
            ),
            self.client.get(
                reverse("finance:expense_update", args=[expense.pk])
            ),
            self.client.get(
                reverse("finance:expense_delete", args=[expense.pk])
            ),
        )
        self.assertEqual([page.status_code for page in pages], [200] * 5)

        for user in (self.supervisor, self.worker):
            with self.subTest(role=user.role):
                self.client.force_login(user)
                self.assertEqual(
                    self.client.get(
                        reverse("finance:expense_detail", args=[expense.pk])
                    ).status_code,
                    403,
                )
                self.assertEqual(
                    self.client.post(
                        reverse("finance:expense_delete", args=[expense.pk]),
                        {"confirm": "yes"},
                    ).status_code,
                    403,
                )

    def test_receipt_download_is_protected_and_serves_the_uploaded_file(self):
        with tempfile.TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                expense = ManualExpense(
                    expense_date=self.today,
                    category=ManualExpense.Category.OTHER,
                    title="Receipt access check",
                    amount=Decimal("10.00"),
                    amount_paid=Decimal("10.00"),
                    payment_method=ManualExpense.PaymentMethod.CASH,
                    created_by=self.farmer,
                    receipt=SimpleUploadedFile(
                        "receipt.pdf",
                        b"%PDF-1.4\nreceipt body",
                        content_type="application/pdf",
                    ),
                )
                expense.full_clean()
                expense.save()

                self.client.force_login(self.farmer)
                response = self.client.get(
                    reverse("finance:expense_receipt", args=[expense.pk])
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    b"".join(response.streaming_content),
                    b"%PDF-1.4\nreceipt body",
                )

                self.client.force_login(self.worker)
                self.assertEqual(
                    self.client.get(
                        reverse("finance:expense_receipt", args=[expense.pk])
                    ).status_code,
                    403,
                )


class FinancialReportingTests(TestCase):
    def setUp(self):
        self.farmer = User.objects.create_user(
            username="reports-farmer",
            password="Secure-test-password-2026",
            role=User.Role.FARMER,
        )
        self.supervisor = User.objects.create_user(
            username="reports-supervisor",
            password="Secure-test-password-2026",
            role=User.Role.SUPERVISOR,
        )
        self.worker_user = User.objects.create_user(
            username="reports-worker",
            password="Secure-test-password-2026",
            role=User.Role.WORKER,
        )
        self.worker = Worker.objects.create(
            user=self.worker_user,
            phone_number="9888000091",
            daily_wage=Decimal("1000.00"),
            assigned_supervisor=self.supervisor,
        )
        self.today = timezone.localdate()
        plot = Plot.objects.create(
            name="Reports plot",
            area_acres=Decimal("1.00"),
            soil_type="Laterite",
            cardamom_variety="Green Gold",
            planting_year=self.today.year - 1,
            created_by=self.farmer,
        )
        harvest = HarvestRecord.objects.create(
            harvest_date=self.today,
            plot=plot,
            quantity=Decimal("10.000"),
            quantity_unit=HarvestRecord.QuantityUnit.KILOGRAM,
            quality_grade="Grade A",
            recorded_by=self.farmer,
        )
        now = timezone.now()
        self.drying = DryingRecord(
            harvest_record=harvest,
            fresh_quantity=Decimal("10.000"),
            fresh_quantity_unit=HarvestRecord.QuantityUnit.KILOGRAM,
            status=DryingStatus.COMPLETED,
            started_at=now - timedelta(hours=2),
            completed_at=now - timedelta(hours=1),
            dried_quantity=Decimal("5.000"),
            dried_quantity_unit="kg",
            recorded_by=self.farmer,
        )
        self.drying.full_clean()
        self.drying.save()

    def create_financial_records(self):
        sale = CardamomSale.objects.create(
            drying_record=self.drying,
            sale_date=self.today,
            buyer_name="Report Buyer",
            quantity_sold=Decimal("1.500"),
            quantity_unit="kg",
            price_per_kg=Decimal("200.00"),
            amount_received=Decimal("100.00"),
            recorded_by=self.farmer,
        )
        expense = ManualExpense.objects.create(
            expense_date=self.today,
            category=ManualExpense.Category.FERTILIZER,
            title="Nutrient mix",
            amount=Decimal("500.00"),
            amount_paid=Decimal("200.00"),
            payment_method=ManualExpense.PaymentMethod.CASH,
            created_by=self.farmer,
        )
        statement = SalaryStatement.objects.create(
            worker=self.worker,
            salary_month=self.today.replace(day=1),
            daily_wage=Decimal("100.00"),
            present_days=10,
            half_days=0,
            absent_days=0,
            created_by=self.farmer,
        )
        payment = Payment.objects.create(
            salary_statement=statement,
            amount=Decimal("300.00"),
            payment_date=self.today,
            method=Payment.Method.UPI,
            recorded_by=self.farmer,
        )
        return sale, expense, statement, payment

    def test_dashboard_uses_sales_expenses_salary_payments_and_dried_stock(self):
        self.create_financial_records()
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("finance:dashboard"),
            {"period": "this_month"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["sales_revenue"], Decimal("300.00"))
        self.assertEqual(response.context["total_expenses"], Decimal("1500.00"))
        self.assertEqual(response.context["net_profit"], Decimal("-1200.00"))
        self.assertEqual(response.context["income_received"], Decimal("100.00"))
        self.assertEqual(
            response.context["pending_customer_payments"],
            Decimal("200.00"),
        )
        self.assertEqual(
            response.context["total_expenses_paid"],
            Decimal("500.00"),
        )
        self.assertEqual(
            response.context["pending_expenses"],
            Decimal("1000.00"),
        )
        self.assertEqual(response.context["available_stock_kg"], Decimal("3.500"))
        self.assertEqual(
            response.context["chart_data"]["monthly_income_expenses"]["datasets"][0]["data"],
            [300.0],
        )
        self.assertEqual(
            set(response.context["chart_data"]),
            {
                "monthly_income_expenses",
                "monthly_profit_loss",
                "expense_categories",
                "monthly_sales",
                "customer_payment_status",
                "expense_payment_status",
            },
        )

    def test_custom_range_errors_do_not_fall_back_to_another_period(self):
        self.create_financial_records()
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("finance:dashboard"),
            {"period": "custom", "date_from": "", "date_to": ""},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["sales_revenue"], Decimal("0.00"))
        self.assertFalse(response.context["has_financial_records"])
        self.assertContains(response, "Choose a start date.")

    def test_transaction_history_uses_existing_sales_expenses_and_salary_payments_once(self):
        self.create_financial_records()
        CardamomSale.objects.create(
            drying_record=self.drying,
            sale_date=self.today,
            buyer_name="Unpaid buyer",
            quantity_sold=Decimal("1.000"),
            quantity_unit="kg",
            price_per_kg=Decimal("200.00"),
            recorded_by=self.farmer,
        )
        ManualExpense.objects.create(
            expense_date=self.today,
            category=ManualExpense.Category.MAINTENANCE,
            title="Unpaid maintenance",
            amount=Decimal("80.00"),
            created_by=self.farmer,
        )
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("finance:transactions"),
            {
                "date_from": self.today.isoformat(),
                "date_to": self.today.isoformat(),
            },
        )

        self.assertEqual(response.status_code, 200)
        rows = response.context["page_obj"].object_list
        self.assertEqual(len(rows), 3)
        self.assertEqual(
            sum((row["income"] for row in rows), Decimal("0.00")),
            Decimal("100.00"),
        )
        self.assertEqual(
            sum((row["expense"] for row in rows), Decimal("0.00")),
            Decimal("500.00"),
        )
        self.assertEqual(
            sum(row["type"] == "Worker Salary Payment" for row in rows),
            1,
        )

    def test_farmer_can_open_reporting_pages_and_other_roles_are_denied(self):
        sale, _, statement, _ = self.create_financial_records()
        pages = (
            "finance:dashboard",
            "finance:reports",
            "finance:transactions",
            "finance:salary_dashboard",
            "finance:expenses",
            "finance:sales",
        )
        self.client.force_login(self.farmer)
        self.assertEqual(
            [self.client.get(reverse(name)).status_code for name in pages],
            [200] * len(pages),
        )
        self.assertEqual(
            self.client.get(
                reverse("finance:sale_detail", args=[sale.pk])
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                reverse("finance:salary_statement", args=[statement.pk])
            ).status_code,
            200,
        )
        self.assertContains(
            self.client.get(reverse("finance:reports")),
            "Financial Reports",
        )
        for user in (self.supervisor, self.worker_user):
            with self.subTest(role=user.role):
                self.client.force_login(user)
                for name in pages:
                    self.assertEqual(
                        self.client.get(reverse(name)).status_code,
                        403,
                        msg=f"{user.role} accessed {name}",
                    )

