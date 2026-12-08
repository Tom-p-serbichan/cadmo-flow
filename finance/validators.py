from pathlib import Path
from uuid import uuid4

from django.core.exceptions import ValidationError


MAX_RECEIPT_SIZE = 5 * 1024 * 1024
ALLOWED_RECEIPT_EXTENSIONS = (".jpeg", ".pdf", ".jpg", ".png")


def receipt_upload_path(instance, filename):
    extension = Path(filename).suffix.lower()
    return f"finance/receipts/{uuid4().hex}{extension}"


def validate_receipt_size(receipt):
    if receipt.size > MAX_RECEIPT_SIZE:
        raise ValidationError("Receipts must be 5 MB or smaller.")


def validate_receipt_signature(receipt):
    extension = Path(receipt.name).suffix.lower()
    if extension not in ALLOWED_RECEIPT_EXTENSIONS:
        raise ValidationError("Upload a PDF, JPG, JPEG, or PNG receipt.")

    signature = receipt.read(8)
    receipt.seek(0)
    valid_signatures = {
        ".pdf": signature.startswith(b"%PDF-"),
        ".jpg": signature.startswith(b"\xff\xd8\xff"),
        ".jpeg": signature.startswith(b"\xff\xd8\xff"),
        ".png": signature.startswith(b"\x89PNG\r\n\x1a\n"),
    }
    if not valid_signatures[extension]:
        raise ValidationError(
            "The receipt contents do not match the selected file type."
        )
