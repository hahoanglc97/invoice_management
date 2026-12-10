# AI Invoice Manager

Purchase invoices of one Vietnamese store: turning supplier invoice photos into confirmed purchase records and historical purchase prices.

## Invoice lifecycle

**Invoice** (Hóa đơn):
A supplier's purchase document, made of one or more ordered pages, recorded in the store's purchase book.
_Avoid_: Bill, receipt, document

**Draft** (Nháp):
An invoice that has not been committed; its values may still change and it never counts in reports.
_Avoid_: Pending invoice, unofficial invoice

**Commit** (Ghi nhận):
The owner's act of confirming a draft's values and moving it into the purchase book.
_Avoid_: Publish, approve, finalize, official purchase

**Committed invoice** (Hóa đơn đã ghi nhận):
An invoice in the purchase book; the only kind of invoice that feeds statistics and price history.
_Avoid_: Official invoice, published invoice

**Reopen** (Mở lại):
The owner's act of returning a committed invoice to draft so its values can be corrected and committed again.
_Avoid_: Void, cancel, unpublish

**Delete** (Xóa):
The owner's act of removing an invoice and its originals entirely, leaving no history.
_Avoid_: Void, cancel

## Catalog

**Supplier** (Nhà cung cấp):
The business that issued an invoice to the store.
_Avoid_: Vendor, seller, partner

**Product** (Sản phẩm):
A thing the store buys, in exactly one unit; the same goods bought in a different unit or pack size are a different product.
_Avoid_: Item, SKU, goods

**Invoice line** (Dòng hàng):
One product on one invoice, with its quantity, unit price and amount.
_Avoid_: Item, row, purchase item

## Evidence

**Original** (Ảnh gốc):
The exact bytes of an uploaded invoice photo, kept unchanged as evidence.
_Avoid_: Image, attachment, file

**Extraction** (Trích xuất):
A machine reading of an invoice's originals that proposes values; it never changes a draft by itself.
_Avoid_: OCR result, AI result, parse
