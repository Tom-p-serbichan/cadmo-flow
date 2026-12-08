from decimal import Decimal

from django.utils import timezone

from .models import DryingRecord


def lock_drying_stock(record_ids):
    ids = sorted(set(record_ids))
    if not ids:
        return {}

    DryingRecord.objects.filter(pk__in=ids).update(updated_at=timezone.now())
    records = DryingRecord.objects.select_for_update().filter(
        pk__in=ids
    ).order_by("pk")
    return {record.pk: record for record in records}


def sold_quantity_in_grams(record_id, *, exclude_sale_id=None):
    from finance.models import CardamomSale

    sales = CardamomSale.objects.filter(drying_record_id=record_id)
    if exclude_sale_id is not None:
        sales = sales.exclude(pk=exclude_sale_id)
    return sum(
        (sale.quantity_sold_grams for sale in sales.only(
            "quantity_sold",
            "quantity_unit",
        )),
        start=Decimal("0"),
    )
