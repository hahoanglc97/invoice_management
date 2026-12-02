import { invoiceImageAccept, invoiceImagePreview } from "./invoiceImages";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { ClientSideRowModelModule, ColumnApiModule, ModuleRegistry, TextEditorModule, type ColDef } from "ag-grid-community";
import { AgGridReact } from "ag-grid-react";
import { Link, useParams } from "react-router-dom";
import { Picker, message, numberLabel, usePage, value, type Api, type Input, type Row } from "./businessUi";
import "ag-grid-community/styles/ag-grid.css";
import "ag-grid-community/styles/ag-theme-quartz.css";

ModuleRegistry.registerModules([ClientSideRowModelModule, ColumnApiModule, TextEditorModule]);

type Field = { key: string; label: string; type?: "date" | "decimal" | "integer" | "check" | "aliases" | "notes"; required?: boolean };
const rows = (entry: unknown) => Array.isArray(entry) ? entry as Row[] : [];
const decimalComparer = (left: unknown, right: unknown) => {
  const parts = (entry: unknown) => {
    const [whole, fraction = ""] = value(entry || "0").split(".");
    const scale = 10n ** 12n;
    const sign = whole.startsWith("-") ? -1n : 1n;
    return BigInt(whole) * scale + sign * BigInt(fraction.padEnd(12, "0"));
  };
  const a = parts(left), b = parts(right);
  return a === b ? 0 : a < b ? -1 : 1;
};
const productFields: Field[] = [
  { key: "canonical_name", label: "Tên sản phẩm", required: true },
  { key: "brand", label: "Thương hiệu" }, { key: "variant", label: "Biến thể" },
  { key: "category", label: "Nhóm sản phẩm" }, { key: "barcode", label: "Mã vạch" },
  { key: "net_content", label: "Dung lượng", type: "decimal" }, { key: "content_unit", label: "Đơn vị dung lượng" },
  { key: "base_unit", label: "Đơn vị cơ sở", required: true },
];
const supplierFields: Field[] = [
  { key: "name", label: "Tên nhà cung cấp", required: true }, { key: "tax_code", label: "Mã số thuế" },
  { key: "phone", label: "Điện thoại" }, { key: "address", label: "Địa chỉ" },
  { key: "aliases", label: "Tên khác (mỗi dòng một tên)", type: "aliases" },
  { key: "notes", label: "Ghi chú", type: "notes" },
];
const invoiceFields: Field[] = [
  { key: "invoice_number", label: "Số hóa đơn" }, { key: "invoice_date", label: "Ngày hóa đơn", type: "date" },
  { key: "monetary_scale", label: "Hệ số tiền tệ đã xác nhận", type: "decimal" },
  { key: "subtotal_amount", label: "Cộng tiền hàng (VND)", type: "decimal" },
  { key: "adjustment_amount", label: "Điều chỉnh hóa đơn (VND)", type: "decimal" },
  { key: "total_amount", label: "Tổng hóa đơn (VND)", type: "decimal" },
  { key: "notes", label: "Ghi chú", type: "notes" },
];
const itemFields: Field[] = [
  { key: "line_number", label: "Số dòng", type: "integer", required: true },
  { key: "raw_product_name", label: "Tên trên hóa đơn" }, { key: "raw_product_code", label: "Mã trên hóa đơn" },
  { key: "raw_packaging", label: "Quy cách trên hóa đơn" },
  { key: "printed_unit_price", label: "Đơn giá in", type: "decimal" },
  { key: "printed_line_amount", label: "Thành tiền in", type: "decimal" },
  { key: "gross_amount", label: "Tiền hàng đã xác nhận (VND)", type: "decimal" },
  { key: "discount_amount", label: "Chiết khấu dòng đã xác nhận (VND)", type: "decimal" },
  { key: "is_free_item", label: "Hàng miễn phí", type: "check" },
];
const statusNames: Record<string, string> = {
  needs_review: "Nháp cần kiểm tra", committed: "Đã ghi nhận", voided: "Đã hủy",
  uploaded: "Đã tải lên", processing: "Đang xử lý", ready: "Sẵn sàng", failed: "Lỗi xử lý",
};

function Grid({ data, columns, label, loading, onEdit }: {
  data: Row[]; columns: ColDef<Row>[]; label: string; loading?: boolean;
  onEdit?: (row: Row, field: string, newValue: unknown) => void;
}) {
  const grid = useRef<AgGridReact<Row>>(null);
  return <>
    <details className="grid-columns">
      <summary>Hiện hoặc ẩn cột</summary>
      {columns.filter(column => column.field).map(column => <label key={column.colId ?? column.field}>
        <input type="checkbox" aria-label={"Hiện cột " + column.headerName} defaultChecked onChange={event =>
          grid.current?.api.setColumnsVisible([column.colId ?? column.field!], event.target.checked)} /> {column.headerName}
      </label>)}
    </details>
    <div className="data-grid ag-theme-quartz" aria-label={label}>
    <AgGridReact<Row> ref={grid} rowData={data} columnDefs={columns} theme="legacy" loading={loading}
      defaultColDef={{ sortable: true, resizable: true, minWidth: 110, flex: 1 }}
      getRowId={params => params.data.id} readOnlyEdit={true}
      localeText={{ noRowsToShow: "Không có dữ liệu", loadingOoo: "Đang tải…" }}
      onCellEditRequest={event => event.colDef.field && onEdit?.(event.data, event.colDef.field, event.newValue)} />
    </div>
  </>;
}

function columns(fields: Field[]): ColDef<Row>[] {
  return fields.map(field => ({
    field: field.key, headerName: field.label,
    ...(field.type === "decimal" ? { comparator: decimalComparer, valueFormatter: ({ value: entry }) => numberLabel(entry) } : {}),
  }));
}

function Fields({ fields, initial }: { fields: Field[]; initial?: Input }) {
  return <div className="form-grid">{fields.map(field => {
    const entry = initial?.[field.key];
    return <label key={field.key}>
      {field.label}
      {field.type === "check"
        ? <input name={field.key} type="checkbox" defaultChecked={Boolean(entry)} />
        : field.type === "notes" || field.type === "aliases"
          ? <textarea name={field.key} rows={3} defaultValue={Array.isArray(entry) ? entry.join("\n") : value(entry)} />
          : <input name={field.key} defaultValue={field.type === "decimal" ? numberLabel(entry) : value(entry)}
              required={field.required} type={field.type === "date" ? "date" : field.type === "integer" ? "number" : "text"}
              min={field.type === "integer" ? 1 : undefined} inputMode={field.type === "decimal" ? "decimal" : undefined} />}
    </label>;
  })}</div>;
}

function readFields(form: FormData, fields: Field[]): Input {
  return Object.fromEntries(fields.map(field => {
    const raw = value(form.get(field.key)).trim();
    if (field.type === "check") return [field.key, form.has(field.key)];
    if (field.type === "aliases") return [field.key, raw ? raw.split(/\r?\n/).map(alias => alias.trim()).filter(Boolean) : []];
    return [field.key, raw ? field.type === "integer" ? Number(raw) : raw : null];
  }));
}

function Editor({ title, onSave, onCancel, children, action = "Lưu" }: {
  title: string; onSave: (form: FormData) => Promise<unknown>; onCancel?: () => void; children: ReactNode; action?: string;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try { await onSave(new FormData(event.currentTarget)); }
    catch (error) { setError(message(error)); }
    finally { setBusy(false); }
  }
  return <form className="editor" onSubmit={event => void submit(event)}>
    <h2>{title}</h2>
    <fieldset disabled={busy}>{children}</fieldset>
    {error && <p role="alert">{error}</p>}
    <div className="pager">
      <button type="submit" disabled={busy}>{action}</button>
      {onCancel && <button type="button" onClick={onCancel} disabled={busy}>Đóng</button>}
    </div>
  </form>;
}

export function Catalog({ api, kind }: { api: Api; kind: "products" | "suppliers" }) {
  const product = kind === "products";
  const label = product ? "Sản phẩm" : "Nhà cung cấp";
  const [query, setQuery] = useState("");
  const [active, setActive] = useState("");
  const [revision, refresh] = useState(0);
  const [selected, setSelected] = useState<Row | "new" | null>(null);
  const [error, setError] = useState("");
  const fields = product ? productFields : supplierFields;
  const page = usePage(api, "/" + kind + "?q=" + encodeURIComponent(query) + (active ? "&active=" + active : ""), revision);
  async function load(id: string) {
    try { setSelected(await api<Row>("/" + kind + "/" + id)); setError(""); }
    catch (error) { setError(message(error)); }
  }
  const card = selected && selected !== "new" ? selected : null;
  const visibleFields = card && product ? fields.filter(field => field.key !== "base_unit") : fields;
  return <>
    <h1>{label}</h1>
    <div className="toolbar">
      <label>Tìm theo tên<input value={query} onChange={event => setQuery(event.target.value)} maxLength={200} /></label>
      <label>Trạng thái<select value={active} onChange={event => setActive(event.target.value)}>
        <option value="">Tất cả</option><option value="true">Đang sử dụng</option><option value="false">Đã ngừng sử dụng</option>
      </select></label>
      <button type="button" onClick={() => setSelected("new")}>Thêm {label.toLowerCase()}</button>
    </div>
    {(error || page.error) && <p role="alert">{error || page.error}</p>}
    <Grid data={page.items} loading={page.loading} label={label} columns={[
      ...columns(fields.slice(0, product ? 3 : 3)),
      { headerName: "Trạng thái", field: "is_active", valueFormatter: ({ value }) => value ? "Đang dùng" : "Ngừng dùng" },
      { headerName: "Chỉnh sửa", sortable: false, cellRenderer: ({ data }: { data: Row }) =>
        <button type="button" onClick={() => void load(data.id)}>Mở</button> },
    ]} />
    {page.controls}
    {selected && <Editor key={"editor-" + (card?.id ?? "new") + (card?.version ?? "")} title={(card ? "Sửa " : "Thêm ") + label.toLowerCase()}
      onCancel={() => setSelected(null)} onSave={async form => {
        const body = readFields(form, visibleFields);
        if (card) body.is_active = form.has("is_active");
        const next = await api<Row>("/" + kind + (card ? "/" + card.id : ""), card ? "PATCH" : "POST", body, card?.version);
        refresh(previous => previous + 1);
        await load(next.id);
      }}>
      <Fields fields={visibleFields} initial={card ?? undefined} />
      {card && <Fields fields={[{ key: "is_active", label: "Đang sử dụng", type: "check" }]} initial={card} />}
    </Editor>}
    {card && <p><Link to={"/bao-cao?view=items&" + (product ? "product_id=" : "supplier_id=") + card.id}>Xem lịch sử mua hàng</Link></p>}
    {card && (product
      ? <Packaging key={"units-" + card.id + card.version} api={api} product={card} reload={() => load(card.id)} />
      : <Mappings key={"mappings-" + card.id + card.version} api={api} supplier={card} reload={() => load(card.id)} />)}
  </>;
}

function Packaging({ api, product, reload }: { api: Api; product: Row; reload: () => Promise<void> }) {
  const units = rows(product.units);
  const fields: Field[] = [
    { key: "unit_name", label: "Tên quy cách", required: true },
    { key: "conversion_factor", label: "Số đơn vị cơ sở trên một quy cách", type: "decimal", required: true },
    { key: "barcode", label: "Mã vạch quy cách" },
  ];
  return <section>
    <h2>Quy cách đóng gói</h2>
    <p>Đơn vị cơ sở: {value(product.base_unit)}</p>
    <ul>{units.map(unit => <li key={unit.id}>{value(unit.unit_name)} × {numberLabel(unit.conversion_factor)}
      {unit.is_active ? "" : " (đã thay thế)"}</li>)}</ul>
    {rows(product.mappings).length > 0 && <div>
      <h3>Tên và mã tại nhà cung cấp</h3>
      <ul>{rows(product.mappings).map(mapping => <li key={mapping.id}>
        {[mapping.supplier_name, mapping.supplier_product_name, mapping.supplier_product_code].map(value).filter(Boolean).join(" · ")}
        {mapping.retired_at ? " (đã thay thế)" : ""}
      </li>)}</ul>
    </div>}
    {Boolean(product.is_active) && <Editor title="Thêm hoặc thay thế quy cách" onSave={async form => {
      const body = { ...readFields(form, fields), retire_unit_id: form.get("retire_unit_id") || null };
      await api("/products/" + product.id + "/units", "POST", body, product.version);
      await reload();
    }}>
      <Fields fields={fields} />
      <label>Quy cách cần thay thế<select name="retire_unit_id">
        <option value="">Thêm quy cách mới</option>
        {units.filter(unit => unit.is_active && !unit.is_base).map(unit => <option key={unit.id} value={unit.id}>{value(unit.unit_name)}</option>)}
      </select></label>
    </Editor>}
  </section>;
}

function useRecord(api: Api, url: string, id: string, revision = 0) {
  const [result, setResult] = useState<Row | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    setError("");
    if (id) api<Row>(url + "/" + id).then(record => { if (live) setResult(record); })
      .catch(error => { if (live) setError(message(error)); });
    return () => { live = false; };
  }, [url, id, revision]);
  return { result: result?.id === id ? result : null, error };
}

function Mappings({ api, supplier, reload }: { api: Api; supplier: Row; reload: () => Promise<void> }) {
  const mappings = rows(supplier.mappings);
  const [product, setProduct] = useState("");
  const record = useRecord(api, "/products", product);
  const fields: Field[] = [
    { key: "supplier_product_name", label: "Tên mặt hàng tại nhà cung cấp", required: true },
    { key: "supplier_product_code", label: "Mã mặt hàng tại nhà cung cấp" },
  ];
  return <section>
    <h2>Tên và mã hàng nhà cung cấp</h2>
    <ul>{mappings.map(mapping => <li key={mapping.id}>
      {value(mapping.supplier_product_name)} {value(mapping.supplier_product_code)}
      {mapping.retired_at ? " (đã thay thế)" : ""}
    </li>)}</ul>
    {Boolean(supplier.is_active) && <Editor title="Xác nhận liên kết sản phẩm" onSave={async form => {
      await api("/suppliers/" + supplier.id + "/mappings", "POST", {
        ...readFields(form, fields), product_id: form.get("product_id") || null,
        product_unit_id: form.get("product_unit_id") || null, retire_mapping_id: form.get("retire_mapping_id") || null,
      }, supplier.version);
      await reload();
    }}>
      <Fields fields={fields} />
      <Picker api={api} kind="products" label="Sản phẩm" name="product_id" onPick={setProduct} />
      <label>Quy cách<select key={product} name="product_unit_id"><option value="">Không chỉ định</option>
        {rows(record.result?.units).filter(unit => unit.is_active).map(unit => <option key={unit.id} value={unit.id}>{value(unit.unit_name)}</option>)}
      </select></label>
      {record.error && <p role="alert">{record.error}</p>}
      <label>Liên kết cần thay thế<select name="retire_mapping_id">
        <option value="">Thêm liên kết mới</option>
        {mappings.filter(mapping => !mapping.retired_at).map(mapping => <option key={mapping.id} value={mapping.id}>{value(mapping.supplier_product_name)}</option>)}
      </select></label>
    </Editor>}
  </section>;
}

function InvoiceEditor({ api, entry, reload }: { api: Api; entry?: Row; reload: (row: Row) => void }) {
  return <Editor title={entry ? "Sửa thông tin hóa đơn nháp" : "Tạo hóa đơn nháp"} onSave={async form => {
    const body = { ...readFields(form, invoiceFields), supplier_id: form.get("supplier_id") || null };
    const printed = Object.fromEntries(["subtotal", "adjustment", "total"].flatMap(key => {
      const source = value(form.get("printed_" + key)).trim();
      return source ? [[key, source]] : [];
    }));
    await reload(await api<Row>("/invoices" + (entry ? "/" + entry.id : ""), entry ? "PATCH" : "POST", {
      ...body, printed_totals: { ...entry?.printed_totals as Input, subtotal: undefined, adjustment: undefined, total: undefined, ...printed },
    }, entry?.version));
  }}>
    <Fields fields={invoiceFields} initial={entry} />
    <Fields fields={[
      { key: "printed_subtotal", label: "Cộng tiền ghi trên hóa đơn" },
      { key: "printed_adjustment", label: "Điều chỉnh ghi trên hóa đơn" },
      { key: "printed_total", label: "Tổng tiền ghi trên hóa đơn" },
    ]} initial={Object.fromEntries(Object.entries((entry?.printed_totals ?? {}) as Input).map(([key, val]) => ["printed_" + key, val]))} />
    <Picker api={api} kind="suppliers" label="Nhà cung cấp" name="supplier_id" initial={value(entry?.supplier_id)} />
  </Editor>;
}

export function InvoiceList({ api }: { api: Api }) {
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [supplier, setSupplier] = useState("");
  const [create, setCreate] = useState(false);
  const [created, setCreated] = useState<Row>();
  const [upload, setUpload] = useState(false);
  const [revision, refresh] = useState(0);
  const params = new URLSearchParams({ q: query });
  for (const [key, entry] of Object.entries({ status, date_from: from, date_to: to, supplier_id: supplier })) {
    if (entry) params.set(key, entry);
  }
  const page = usePage(api, "/invoices?" + params, revision);
  return <>
    <h1>Hóa đơn</h1>
    <div className="toolbar">
      <label>Số hóa đơn<input value={query} onChange={event => setQuery(event.target.value)} /></label>
      <label>Từ ngày<input type="date" value={from} onChange={event => setFrom(event.target.value)} /></label>
      <label>Đến ngày<input type="date" value={to} onChange={event => setTo(event.target.value)} /></label>
      <label>Trạng thái<select value={status} onChange={event => setStatus(event.target.value)}>
        <option value="">Tất cả</option>
        {Object.entries(statusNames).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>
      <Picker api={api} kind="suppliers" label="Nhà cung cấp" name="filter_supplier" onPick={setSupplier} filterActive={false} />
      <button type="button" onClick={() => setCreate(!create)}>{create ? "Đóng biểu mẫu" : "Thêm hóa đơn nháp"}</button>
      <button type="button" onClick={() => setUpload(!upload)}>{upload ? "Đóng tải ảnh" : "Tải ảnh và trích xuất"}</button>
    </div>
    {upload && <IntakeEditor api={api} refresh={() => refresh(previous => previous + 1)} />}
    {create && <InvoiceEditor api={api} reload={entry => {
      setCreated(entry);
      setCreate(false);
      refresh(previous => previous + 1);
    }} />}
    {created && <p role="status"><Link to={"/hoa-don/" + created.id}>Mở hóa đơn vừa tạo</Link></p>}
    {page.error && <p role="alert">{page.error}</p>}
    <Grid data={page.items} loading={page.loading} label="Danh sách hóa đơn" columns={[
      { field: "invoice_number", headerName: "Số hóa đơn", cellRenderer: ({ data }: { data: Row }) =>
        <Link to={"/hoa-don/" + data.id}>{value(data.invoice_number) || "Chưa có số"}</Link> },
      { field: "supplier_name", headerName: "Nhà cung cấp" },
      { field: "invoice_date", headerName: "Ngày hóa đơn" },
      { field: "item_count", headerName: "Số dòng" },
      { field: "pending_review_count", headerName: "Cần đối chiếu" },
      { field: "status", headerName: "Trạng thái", valueFormatter: ({ value: entry }) => statusNames[entry] ?? entry },
      ...columns([{ key: "total_amount", label: "Tổng tiền (VND)", type: "decimal" }]),
      { field: "created_at", headerName: "Thời điểm tạo", valueFormatter: ({ value: entry }) =>
        entry ? new Date(entry).toLocaleString("vi-VN", { timeZone: "Asia/Ho_Chi_Minh" }) : "" },
    ]} />
    {page.controls}
  </>;
}

type Quantity = { quantity?: string; raw_unit?: string; product_unit_id?: string };

function LineEditor({ api, invoice, entry, seed, reload, close }: {
  api: Api; invoice: Row; entry?: Row; seed?: Row; reload: () => void; close: () => void;
}) {
  const [product, setProduct] = useState(value(entry?.product_id));
  const selected = useRecord(api, "/products", product);
  const supplier = useRecord(api, "/suppliers", value(invoice.supplier_id));
  const initialQuantities = (entry ?? seed)?.raw_quantities;
  const [quantities, setQuantities] = useState<Quantity[]>(Array.isArray(initialQuantities) ? initialQuantities : []);
  const [mapping, setMapping] = useState(value(entry?.supplier_product_id));
  const units = rows(selected.result?.units).filter(unit => unit.is_active ||
    (entry?.raw_quantities as Quantity[] | undefined)?.some(part => part.product_unit_id === unit.id));
  function setQuantity(index: number, patch: Quantity) {
    setQuantities(previous => previous.map((part, position) => position === index ? { ...part, ...patch } : part));
  }
  const chooseProduct = (id: string) => {
    if (id !== product) {
      setQuantities(previous => previous.map(part => ({ ...part, product_unit_id: "" })));
      setMapping("");
      setProduct(id);
    }
  };
  return <Editor title={entry ? "Sửa dòng hàng" : "Thêm dòng hàng"} onCancel={close} onSave={async form => {
    await api(entry ? "/invoice-items/" + entry.id : "/invoices/" + invoice.id + "/items", entry ? "PATCH" : "POST", {
      ...readFields(form, itemFields), product_id: product || null, supplier_product_id: mapping || null,
      raw_quantities: quantities.map(part => ({ quantity: part.quantity?.trim(), raw_unit: part.raw_unit?.trim() || null,
        product_unit_id: part.product_unit_id || null })),
    }, invoice.version);
    reload();
  }}>
    <Fields fields={itemFields} initial={entry ?? seed} />
    <Picker api={api} kind="products" label="Sản phẩm" name="line_product" initial={product} onPick={chooseProduct} />
    <label>Mã nhà cung cấp<select value={mapping} onChange={event => setMapping(event.target.value)}>
      <option value="">Không liên kết</option>
      {mapping && !rows(supplier.result?.mappings).some(link => link.id === mapping) && <option value={mapping}>{mapping}</option>}
      {rows(supplier.result?.mappings).filter(link => link.product_id === product && (!link.retired_at || link.id === mapping))
        .map(link => <option key={link.id} value={link.id}>{value(link.supplier_product_code ?? link.supplier_product_name)}</option>)}
    </select></label>
    {(selected.error || supplier.error) && <p role="alert">{selected.error || supplier.error}</p>}
    <h3>Số lượng theo quy cách</h3>
    {quantities.map((part, index) => <div className="quantity" key={index}>
      <label>Số lượng {index + 1}<input inputMode="decimal" required value={part.quantity ?? ""}
        onChange={event => setQuantity(index, { quantity: event.target.value })} /></label>
      <label>Đơn vị ghi trên hóa đơn {index + 1}<input value={part.raw_unit ?? ""}
        onChange={event => setQuantity(index, { raw_unit: event.target.value })} /></label>
      <label>Quy cách đã xác nhận {index + 1}<select value={part.product_unit_id ?? ""}
        onChange={event => setQuantity(index, { product_unit_id: event.target.value })}>
        <option value="">Chưa xác nhận</option>
        {part.product_unit_id && !units.some(unit => unit.id === part.product_unit_id) &&
          <option value={part.product_unit_id}>{part.product_unit_id}</option>}
        {units.map(unit => <option key={unit.id} value={unit.id}>
          {value(unit.unit_name)} × {numberLabel(unit.conversion_factor)}{unit.is_active ? "" : " (đã thay thế)"}
        </option>)}
      </select></label>
      <button type="button" onClick={() => setQuantities(previous => previous.filter((_, position) => position !== index))}>Bỏ</button>
    </div>)}
    <button type="button" disabled={quantities.length >= 30} onClick={() => setQuantities(previous => [...previous, {}])}>Thêm số lượng</button>
  </Editor>;
}

const lineColumns = (editable = false): ColDef<Row>[] => [
  { field: "line_number", headerName: "Dòng", width: 90, minWidth: 75 },
  { field: "raw_product_name", headerName: "Tên trên hóa đơn", editable },
  { field: "canonical_name", headerName: "Sản phẩm" },
  { field: "raw_product_code", headerName: "Mã hàng gốc" },
  { field: "raw_quantities", headerName: "Số lượng và đơn vị gốc", valueFormatter: ({ value: entry }) =>
    Array.isArray(entry) ? entry.map((part: Quantity) => [part.quantity, part.raw_unit].filter(Boolean).join(" ")).join(" + ") : "" },
  { field: "raw_packaging", headerName: "Quy cách gốc" },
  { field: "base_unit", headerName: "Đơn vị cơ sở" },
  ...columns([
    { key: "base_quantity", label: "SL quy đổi", type: "decimal" },
    { key: "printed_unit_price", label: "Đơn giá in", type: "decimal" },
    { key: "net_amount", label: "Tiền ròng (VND)", type: "decimal" },
    { key: "effective_unit_price", label: "Đơn giá quy đổi", type: "decimal" },
  ]),
];

export function PurchaseList({ api }: { api: Api }) {
  const [status, setStatus] = useState("committed");
  const [product, setProduct] = useState("");
  const [supplier, setSupplier] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const params = new URLSearchParams({ status });
  for (const [key, entry] of Object.entries({ product_id: product, supplier_id: supplier, date_from: from, date_to: to })) {
    if (entry) params.set(key, entry);
  }
  const page = usePage(api, "/invoice-items?" + params);
  return <>
    <h1>Dòng mua hàng</h1>
    <div className="toolbar">
      <label>Phạm vi<select value={status} onChange={event => setStatus(event.target.value)}>
        <option value="committed">Đã ghi nhận</option><option value="needs_review">Nháp cần kiểm tra</option>
      </select></label>
      <Picker api={api} kind="products" label="Sản phẩm" name="filter_product" onPick={setProduct} filterActive={false} />
      <Picker api={api} kind="suppliers" label="Nhà cung cấp" name="filter_supplier" onPick={setSupplier} filterActive={false} />
      <label>Từ ngày<input type="date" value={from} onChange={event => setFrom(event.target.value)} /></label>
      <label>Đến ngày<input type="date" value={to} onChange={event => setTo(event.target.value)} /></label>
    </div>
    {page.error && <p role="alert">{page.error}</p>}
    <Grid data={page.items} loading={page.loading} label="Dòng mua hàng" columns={[
      ...lineColumns(), { field: "invoice_date", headerName: "Ngày hóa đơn" },
      { field: "supplier_name", headerName: "Nhà cung cấp" },
      { headerName: "Hóa đơn", cellRenderer: ({ data }: { data: Row }) => <Link to={"/hoa-don/" + value(data.invoice_id)}>Mở</Link> },
    ]} />
    {page.controls}
  </>;
}

function Evidence({ api, invoice, reload }: { api: Api; invoice: Row; reload: () => void }) {
  const pages = rows(invoice.pages);
  const [selected, setSelected] = useState<number | null>(null);
  const [error, setError] = useState("");
  const active = pages.find(page => Number(page.page_number) === selected) ?? pages[0];
  const draft = ["needs_review", "ready"].includes(value(invoice.status));
  return <section className="evidence">
    <h2>Ảnh hóa đơn</h2>
    {pages.length > 0 && <div className="pager" aria-label="Chọn trang">
      {pages.map(page => <button key={page.id} type="button" aria-pressed={page.id === active?.id}
        onClick={() => { setSelected(Number(page.page_number)); setError(""); }}>Trang {value(page.page_number)}</button>)}
    </div>}
    {active ? <a href={"/api/assets/" + value(active.asset_id) + "/content"} target="_blank" rel="noreferrer">
      <img src={invoiceImagePreview("/api/assets/" + value(active.asset_id) + "/content")} alt={"Hóa đơn, trang " + value(active.page_number)}
        onError={() => setError("Không thể tải ảnh hóa đơn.")} />
    </a> : <p>Chưa có ảnh hóa đơn.</p>}
    {error && <p role="alert">{error}</p>}
    {draft && <Editor key={invoice.id + invoice.version} title="Đính kèm ảnh gốc" action="Lưu ảnh" onSave={async form => {
      const page = Number(form.get("page"));
      const file = form.get("image");
      if (!(file instanceof File) || !file.size) throw new Error("Vui lòng chọn ảnh hóa đơn.");
      if (file.size > 12 * 1024 * 1024) throw new Error("Ảnh vượt quá 12 MiB.");
      if (pages.some(entry => entry.page_number === page) && !window.confirm("Thay ảnh ở trang này?")) return;
      await api("/invoices/" + invoice.id + "/pages/" + page + "/content", "PUT", file, invoice.version);
      setSelected(page);
      setError("");
      reload();
    }}>
      <div className="form-grid">
        <label>Số trang<input type="number" name="page" min={1} max={100} required
          defaultValue={Array.from({ length: 100 }, (_, index) => index + 1)
            .find(number => !pages.some(page => page.page_number === number)) ?? 100} /></label>
        <label>Ảnh JPEG, PNG, WebP hoặc HEIC/HEIF<input type="file" name="image" accept={invoiceImageAccept} required /></label>
      </div>
    </Editor>}
    {draft && active && <button type="button" onClick={async () => {
      if (!window.confirm("Gỡ liên kết ảnh khỏi hóa đơn nháp?")) return;
      try {
        await api("/invoices/" + invoice.id + "/pages/" + value(active.page_number), "DELETE", undefined, invoice.version);
        setError("");
        reload();
      } catch (error) { setError(message(error)); }
    }}>Gỡ trang hiện tại</button>}
  </section>;
}

export function InvoiceDetail({ api }: { api: Api }) {
  const { id = "" } = useParams();
  const [revision, setRevision] = useState(0);
  const { result: invoice, error } = useRecord(api, "/invoices", id, revision);
  const page = usePage(api, "/invoice-items?invoice_id=" + id + "&status=" + value(invoice?.status ?? "needs_review"), revision);
  const [line, setLine] = useState<Row | "new" | null>(null);
  const [lineSeed, setLineSeed] = useState<Row>();
  const [actionError, setActionError] = useState("");
  const [removed, setRemoved] = useState(false);
  const [editing, setEditing] = useState(false);
  const processing = invoice?.status === "uploaded" || invoice?.status === "processing";
  useEffect(() => {
    if (!processing) return;
    const timer = window.setInterval(() => setRevision(previous => previous + 1), 2500);
    return () => window.clearInterval(timer);
  }, [processing, id]);
  const reload = () => {
    setActionError("");
    setLine(null);
    setLineSeed(undefined);
    setRevision(previous => previous + 1);
  };
  if (removed) return <><h1>Đã xóa hóa đơn nháp</h1><Link to="/hoa-don">Về danh sách hóa đơn</Link></>;
  if (error) return <p role="alert">{error}</p>;
  if (!invoice) return <p role="status">Đang tải hóa đơn…</p>;
  const draft = ["needs_review", "ready"].includes(value(invoice.status));
  const issues = Array.isArray(invoice.issues) ? invoice.issues as string[] : [];
  return <>
    <Link to="/hoa-don">Danh sách hóa đơn</Link>
    <h1>Hóa đơn {value(invoice.invoice_number) || "chưa có số"}</h1>
    <p>{statusNames[value(invoice.status)]} · {value(invoice.invoice_date) || "Chưa có ngày"}
      {invoice.total_amount === null ? "" : " · " + numberLabel(invoice.total_amount) + " VND"}</p>
    {(actionError || page.error) && <p role="alert">{actionError || page.error}</p>}
    <ExtractionPanel api={api} invoice={invoice} revision={revision} reload={reload} />
    <InvoiceReview api={api} invoice={invoice} revision={revision} lines={page.items} reload={reload}
      onProposal={proposal => {
        setLineSeed({ ...proposal, line_number: undefined });
        setLine("new");
      }} />
    {issues.length > 0 && <ul aria-label="Cần đối chiếu">{issues.map(issue => <li key={issue}>{issue}</li>)}</ul>}
    {draft && <div className="pager">
      <button type="button" onClick={() => setEditing(!editing)}>{editing ? "Đóng biểu mẫu" : "Sửa thông tin hóa đơn"}</button>
      <button type="button" onClick={async () => {
        if (!window.confirm("Xóa hóa đơn nháp và các dòng hàng?")) return;
        try { await api("/invoices/" + id, "DELETE", undefined, invoice.version); setRemoved(true); }
        catch (error) { setActionError(message(error)); }
      }}>Xóa hóa đơn nháp</button>
    </div>}
    {draft && editing && <InvoiceEditor key={invoice.version} entry={invoice} api={api} reload={() => {
      setEditing(false);
      reload();
    }} />}
    <div className="invoice-workspace">
      <section>
        <h2>Dòng hàng</h2>
        {draft && <button type="button" onClick={() => { setLineSeed(undefined); setLine("new"); }}>Thêm dòng hàng</button>}
        <Grid label="Dòng hàng hóa đơn" data={page.items} loading={page.loading} columns={[
          ...lineColumns(draft),
          ...(draft ? [{ headerName: "Thao tác", sortable: false, cellRenderer: ({ data }: { data: Row }) => <div className="grid-actions">
            <button type="button" onClick={() => setLine(data)}>Sửa dòng</button>
            <button type="button" onClick={async () => {
              if (!window.confirm("Xóa dòng hàng này?")) return;
              try { await api("/invoice-items/" + data.id, "DELETE", undefined, Number(data.invoice_version)); reload(); }
              catch (error) { setActionError(message(error)); }
            }}>Xóa dòng</button>
          </div>, minWidth: 150, pinned: "right" as const }] : []),
        ]} onEdit={async (row, field, next) => {
          try {
            await api("/invoice-items/" + row.id, "PATCH", { [field]: value(next).trim() || null }, Number(row.invoice_version));
            reload();
          } catch (error) { setActionError(message(error)); }
        }} />
        {page.controls}
        {draft && line && <LineEditor key={line === "new" ? lineSeed?.id ?? "new" : line.id} api={api} invoice={{
          ...invoice, version: line === "new" ? invoice.version : Number(line.invoice_version),
        }} entry={line === "new" ? undefined : line} seed={line === "new" ? lineSeed : undefined}
          reload={reload} close={() => setLine(null)} />}
      </section>
      <Evidence api={api} invoice={invoice} reload={reload} />
    </div>
  </>;
}

function IntakeEditor({ api, refresh }: { api: Api; refresh: () => void }) {
  const [files, setFiles] = useState<File[]>([]);
  const [grouping, setGrouping] = useState("");
  const [documents, setDocuments] = useState<{ invoice_id: string; job_id: string }[]>([]);
  const requestKey = useRef<string | null>(null);
  const reset = () => { requestKey.current = null; setDocuments([]); };
  return <Editor title="Tải ảnh hóa đơn" action="Đưa vào hàng đợi" onSave={async form => {
    if (!files.length || files.length > 10) throw new Error("Hãy chọn từ 1 đến 10 ảnh.");
    if (files.length > 1 && !grouping) throw new Error("Hãy xác nhận cách nhóm và thứ tự ảnh.");
    const pages = files.map((_, file_index) => ({ file_index }));
    const body = new FormData();
    files.forEach(file => body.append("files", file));
    body.append("groups", JSON.stringify({ groups: grouping === "split" ? pages.map(page => [page]) : [pages],
      vision_consent: form.has("vision_consent") }));
    requestKey.current ??= crypto.randomUUID();
    const result = await api<{ documents: { invoice_id: string; job_id: string }[] }>("/assets/upload", "POST", body, undefined, requestKey.current);
    setDocuments(result.documents);
    refresh();
  }}>
    <label>Ảnh hóa đơn (tối đa 10 ảnh)<input type="file" accept={invoiceImageAccept} multiple required
      onChange={event => { setFiles(Array.from(event.target.files ?? [])); setGrouping(""); reset(); }} /></label>
    {files.length > 0 && <ol aria-label="Thứ tự trang">{files.map((file, index) => <li key={index}>
      {file.name}{" "}
      <button type="button" disabled={index === 0} aria-label={"Đưa ảnh " + (index + 1) + " lên"} onClick={() => {
        setFiles(current => current.map((entry, position) =>
          position === index - 1 ? current[index] : position === index ? current[index - 1] : entry));
        reset();
      }}>Lên</button>
    </li>)}</ol>}
    {files.length > 1 && <label>Cách nhóm ảnh<select value={grouping} required onChange={event => {
      setGrouping(event.target.value); reset();
    }}>
      <option value="">Chọn cách nhóm</option><option value="single">Một hóa đơn theo thứ tự trên</option>
      <option value="split">Mỗi ảnh là một hóa đơn</option>
    </select></label>}
    <label><input type="checkbox" name="vision_consent" onChange={reset} />
      Cho phép gửi vùng ảnh cần thiết cho OpenAI khi cấu hình máy chủ cho phép
    </label>
    {documents.length > 0 && <ul aria-label="Hóa đơn đang xử lý">{documents.map((entry, index) =>
      <li key={entry.invoice_id}><Link to={"/hoa-don/" + entry.invoice_id}>Mở hóa đơn {index + 1}</Link></li>
    )}</ul>}
  </Editor>;
}

const extractionNames: Record<string, string> = {
  local_ocr: "OCR tại máy chủ", ocr_text_llm: "Trích xuất từ văn bản", vision_llm: "Trích xuất từ ảnh",
};
const extractionStates: Record<string, string> = {
  completed: "Đã xử lý", skipped: "Đã bỏ qua", failed: "Chưa xử lý được",
};

function ExtractionPanel({ api, invoice, revision, reload }: { api: Api; invoice: Row; revision: number; reload: () => void }) {
  const history = usePage(api, "/invoices/" + invoice.id + "/extraction", revision);
  const [ocr, setOcr] = useState<{ page_number: number; raw_text: string;
    structured_output: { rows?: { id: string; cells: string[] }[] } }[]>([]);
  const [error, setError] = useState("");
  const retryKey = useRef<string | null>(null);
  const retry = rows(invoice.pages).length > 0 && ["failed", "needs_review", "ready"].includes(value(invoice.status));
  if (!retry && !history.items.length && !["processing", "uploaded", "failed"].includes(value(invoice.status))) return null;

  const observed = (entry: unknown) => typeof entry === "object" && entry !== null
    && (entry as Input).basis === "observed" ? value((entry as Input).value) : "";
  return <section aria-label="Trích xuất hóa đơn">
    <h2>Trích xuất hóa đơn</h2>
    {(error || history.error) && <p role="alert">{error || history.error}</p>}
    {["uploaded", "processing"].includes(value(invoice.status)) &&
      <p role="status">Ảnh đang chờ hoặc đang được xử lý. Trạng thái sẽ tự cập nhật.</p>}
    {invoice.status === "failed" && <p role="alert">Không thể đọc ảnh sau nhiều lần thử.</p>}
    {history.items.map(run => {
      const proposal = (run.normalized_response ?? {}) as Input;
      const fields = [
        ["Số hóa đơn", proposal.invoice_number], ["Ngày", proposal.invoice_date], ["Nhà cung cấp", proposal.supplier_name],
        ["Tổng ghi trên hóa đơn", proposal.invoice_total], ["Hệ số tiền tệ", proposal.monetary_scale],
      ] as const;
      return <details key={run.id}>
        <summary>{extractionNames[value(run.extraction_method)]} · {extractionStates[value(run.status)]}
          {run.created_at ? " · " + new Date(value(run.created_at)).toLocaleString("vi-VN", {timeZone: "Asia/Ho_Chi_Minh"}) : ""}</summary>
        {run.extraction_method === "local_ocr" && <button type="button" onClick={async () => {
          try { setOcr(await api("/jobs/" + value(run.job_id) + "/ocr")); setError(""); }
          catch (error) { setError(message(error)); }
        }}>Xem văn bản OCR</button>}
        <dl>{fields.filter(([, entry]) => observed(entry)).map(([label, entry]) =>
          <div key={label}><dt>{label}</dt><dd>{observed(entry)}</dd></div>)}</dl>
        {Array.isArray(proposal.items) && proposal.items.length > 0 && <ol>
          {proposal.items.map((line: Input, index: number) => <li key={index}>
            {[observed(line.name), ...(Array.isArray(line.quantities) ? line.quantities.map(part =>
              [observed(part.amount), observed(part.unit)].filter(Boolean).join(" ")) : []),
              observed(line.unit_price), observed(line.line_amount)].filter(Boolean).join(" · ")}
          </li>)}
        </ol>}
        <ul>{Array.isArray(run.findings) && run.findings.map((entry: Input, index: number) =>
          <li key={index}>{value(entry.message)}</li>)}</ul>
      </details>;
    })}
    {history.items.length > 0 && history.controls}
    {ocr.map(page => <details key={page.page_number} open><summary>Văn bản OCR, trang {page.page_number}</summary>
      <pre className="ocr-text">{page.structured_output.rows?.map(row => row.id + ": " + row.cells.join(" | ")).join("\n")
        || page.raw_text || "Chưa đọc được văn bản."}</pre></details>)}
    {retry && <Editor title="Xử lý ảnh hóa đơn" action="Đưa vào hàng đợi" onSave={async form => {
      retryKey.current ??= crypto.randomUUID();
      await api("/invoices/" + invoice.id + "/retry", "POST", { vision_consent: form.has("vision_consent") },
        invoice.version, retryKey.current);
      retryKey.current = null;
      setOcr([]);
      reload();
    }}>
      <label><input type="checkbox" name="vision_consent" onChange={() => { retryKey.current = null; }} />
        Cho phép gửi vùng ảnh cần thiết cho OpenAI khi cấu hình máy chủ cho phép
      </label>
    </Editor>}
  </section>;
}

export function ReviewCenter({ api }: { api: Api }) {
  const [status, setStatus] = useState("pending");
  const tasks = usePage(api, "/reviews?status=" + status);
  return <>
    <h1>Hóa đơn cần kiểm tra</h1>
    <label>Trạng thái kiểm tra<select value={status} onChange={event => setStatus(event.target.value)}>
      <option value="pending">Chưa xử lý</option><option value="resolved">Đã giải quyết</option>
      <option value="dismissed">Đã bỏ qua</option>
      <option value="superseded">Đã thay thế</option>
    </select></label>
    {tasks.error && <p role="alert">{tasks.error}</p>}
    <Grid data={tasks.items} loading={tasks.loading} label="Mục kiểm tra hóa đơn" columns={[
      { field: "question", headerName: "Nội dung", minWidth: 280 },
      { field: "invoice_number", headerName: "Số hóa đơn" },
      { headerName: "Hóa đơn", cellRenderer: ({ data }: { data: Row }) =>
        <Link to={"/hoa-don/" + value(data.invoice_id)}>Mở hóa đơn</Link> },
    ]} />
    {tasks.controls}
  </>;
}

const reviewFields: Record<string, Field[]> = {
  date: [{ key: "invoice_date", label: "Ngày đã xác nhận", type: "date", required: true }],
  scale: [{ key: "monetary_scale", label: "Hệ số tiền đã xác nhận", type: "decimal", required: true }],
  totals: [
    { key: "subtotal_amount", label: "Tiền hàng đã đối chiếu (VND)", type: "decimal", required: true },
    { key: "adjustment_amount", label: "Điều chỉnh đã đối chiếu (VND)", type: "decimal", required: true },
    { key: "total_amount", label: "Tổng đã đối chiếu (VND)", type: "decimal", required: true },
  ],
};

function ReviewAnswer({ api, task, invoice, lines, reload, onProposal }: {
  api: Api; task: Row; invoice: Row; lines: Row[]; reload: () => void; onProposal: (entry: Row) => void;
}) {
  const code = value(task.issue_code);
  const fields = reviewFields[code] ?? [];
  const input = ["supplier", "product", "source_confirmation"].includes(code) || !!fields.length;
  const requestKey = useRef<string | null>(null);
  const candidates = Array.isArray(task.candidates) ? task.candidates as (Row | string)[] : [];
  const selectedLine = lines.find(line => value(task.field_path) === "items." + line.id);
  if (["lines", "suggested_lines"].includes(code) && candidates.length > 0) return <details>
    <summary>{value(task.question)}</summary>
    <ul>{candidates.filter((candidate): candidate is Row => typeof candidate !== "string").map(candidate => <li key={candidate.id}>
      {value(candidate.raw_product_name ?? candidate.raw_product_code)} · {extractionNames[value(candidate.method)]}
      {" "}<button type="button" onClick={() => onProposal(candidate)}>Mở đề xuất trong dòng nháp</button>
      {rows(candidate.suggestions).length > 0 && <p>Gợi ý danh mục: {rows(candidate.suggestions).map(item =>
        [item.canonical_name, item.variant, item.net_content, item.content_unit].map(value).filter(Boolean).join(" ")
      ).join(", ")}</p>}
    </li>)}</ul>
  </details>;
  if (task.severity === "warning") return <details>
    <summary>{value(task.question)}</summary>
    <Editor title="Bỏ qua cảnh báo" action="Xác nhận bỏ qua" onSave={async form => {
      requestKey.current ??= crypto.randomUUID();
      await api("/reviews/" + task.id + "/resolve", "POST", {
        action: "dismiss", reason: value(form.get("reason")).trim(),
      }, invoice.version, requestKey.current);
      requestKey.current = null;
      reload();
    }}>
      <label>Lý do bỏ qua<textarea name="reason" maxLength={1000} required onChange={() => { requestKey.current = null; }} /></label>
    </Editor>
  </details>;
  if (!input) return <div>
    <p>{value(task.question)}{selectedLine && " · Dòng " + value(selectedLine.line_number)}</p>
    {code === "duplicate" && <ul>{candidates.filter((candidate): candidate is Row => typeof candidate !== "string")
      .map(candidate => <li key={candidate.id}>
        <Link to={"/hoa-don/" + candidate.id}>
          {value(candidate.invoice_number) || "Hóa đơn chưa có số"} · {value(candidate.invoice_date)}
        </Link>
      </li>)}</ul>}
    {["lines", "quantity", "amount"].includes(code) && <p>Cập nhật dòng hàng ở bảng bên dưới.</p>}
  </div>;
  return <details>
    <summary>{value(task.question)}{selectedLine && " · Dòng " + value(selectedLine.line_number)}</summary>
    <Editor title="Trả lời mục kiểm tra" action="Xác nhận câu trả lời" onSave={async form => {
      const patch = readFields(form, fields);
      if (code === "supplier") patch.supplier_id = form.get("supplier_id") || null;
      if (code === "product") {
        const match = value(form.get("product_match"));
        if (match) {
          const [product, mapping] = match.split("|");
          patch.product_id = product;
          patch.supplier_product_id = mapping || null;
        } else {
          patch.product_id = form.get("product_id") || null;
          patch.supplier_product_id = null;
        }
      }
      const runId = value(form.get("run_id"));
      const sourceId = value(form.get("source_id")).trim();
      const itemId = value(form.get("item_id"));
      if ([runId, sourceId, itemId].some(Boolean) && ![runId, sourceId, itemId].every(Boolean)) {
        throw new Error("Cần chọn đủ dòng hàng, lượt trích xuất và mã nguồn.");
      }
      requestKey.current ??= crypto.randomUUID();
      await api("/reviews/" + task.id + "/resolve", "POST", {
        value: patch, reason: value(form.get("reason")).trim() || null,
        evidence: runId ? [{ run_id: runId, source_id: sourceId, item_id: itemId, field_name: form.get("field_name") }] : [],
        commit_when_ready: form.has("commit_when_ready"),
      }, invoice.version, requestKey.current);
      requestKey.current = null;
      reload();
    }}>
      <div onChange={() => { requestKey.current = null; }}>
        {fields.length > 0 && <Fields fields={fields} initial={invoice} />}
        {code === "date" && candidates.length > 0 && <p>Ngày đề xuất: {candidates.filter(item => typeof item === "string").join(", ")}</p>}
        {code === "supplier" && <>
          {candidates.length > 0 && <p>Gợi ý: {candidates.map(candidate => typeof candidate === "string" ? candidate : value(candidate.name)).join(", ")}</p>}
          <Picker api={api} kind="suppliers" label="Nhà cung cấp" name="supplier_id" />
        </>}
        {code === "product" && <>
          {candidates.length > 0 && <label>Sản phẩm gợi ý<select name="product_match">
            <option value="">Chọn từ danh mục bên dưới</option>
            {candidates.filter((candidate): candidate is Row => typeof candidate !== "string").map(candidate =>
              <option key={candidate.id} value={candidate.id + "|" + value(candidate.mapping_id)}>
                {[candidate.canonical_name, candidate.brand, candidate.variant, candidate.net_content, candidate.content_unit]
                  .map(value).filter(Boolean).join(" · ")}
              </option>)}
          </select></label>}
          <Picker api={api} kind="products" label="Sản phẩm" name="product_id" />
        </>}
        {code === "source_confirmation" && <>
          <label>Ghi rõ đã đối chiếu và chọn dữ liệu nào<textarea name="reason" required maxLength={1000} /></label>
          <details><summary>Gắn bằng chứng vào dòng hàng</summary>
            <label>Dòng hàng<select name="item_id"><option value="">Không gắn</option>
              {lines.map(line => <option key={line.id} value={line.id}>{value(line.line_number)} · {value(line.raw_product_name)}</option>)}
            </select></label>
            <label>Lượt trích xuất<select name="run_id"><option value="">Chưa chọn</option>
              {((task.context as Input)?.run_ids as string[] ?? []).map(run => <option key={run} value={run}>{run}</option>)}
            </select></label>
            <label>Mã hàng hoặc trang OCR<input name="source_id" placeholder="p1-r2 hoặc p1" /></label>
            <label>Trường bằng chứng<select name="field_name"><option value="quantity">Số lượng</option>
              <option value="product">Sản phẩm</option><option value="unit_price">Đơn giá</option><option value="amount">Tiền hàng</option>
            </select></label>
          </details>
        </>}
        <label><input type="checkbox" name="commit_when_ready" /> Ghi nhận nếu đây là mục bắt buộc cuối cùng</label>
      </div>
    </Editor>
  </details>;
}

function InvoiceReview({ api, invoice, revision, lines, reload, onProposal }: {
  api: Api; invoice: Row; revision: number; lines: Row[]; reload: () => void; onProposal: (entry: Row) => void;
}) {
  const tasks = usePage(api, "/reviews?invoice_id=" + invoice.id, revision);
  const [error, setError] = useState("");
  const [voiding, setVoiding] = useState(false);
  const [busy, setBusy] = useState(false);
  const commandKey = useRef<string | null>(null);
  const [evidence, setEvidence] = useState<Row[]>([]);
  const draft = ["needs_review", "ready"].includes(value(invoice.status));
  const path = "/invoices/" + invoice.id;
  useEffect(() => {
    let current = true;
    if (["committed", "voided"].includes(value(invoice.status))) {
      api<Row[]>(path + "/evidence").then(entries => { if (current) setEvidence(entries); })
        .catch(problem => { if (current) setError(message(problem)); });
    } else setEvidence([]);
    return () => { current = false; };
  }, [path, invoice.status]);
  async function check(commit: boolean) {
    setError("");
    setBusy(true);
    try {
      if (commit) commandKey.current ??= crypto.randomUUID();
      await api(path + (commit ? "/commit" : "/review"), "POST", {}, invoice.version, commit ? commandKey.current! : undefined);
      commandKey.current = null;
      reload();
    } catch (error) {
      setError(message(error));
      reload();
    } finally { setBusy(false); }
  }
  return <section aria-label="Đối chiếu và ghi nhận" className="invoice-review">
    {draft && <>
      <h2>Đối chiếu và ghi nhận</h2>
      <div className="pager">
        <button type="button" disabled={busy} onClick={() => void check(false)}>Làm mới mục kiểm tra</button>
        {invoice.status === "ready" && <button type="button" disabled={busy} onClick={() => {
          if (window.confirm("Ghi nhận hóa đơn vào sổ mua hàng?")) void check(true);
        }}>Ghi nhận hóa đơn</button>}
      </div>
      {tasks.items.map(task => <ReviewAnswer key={task.id} api={api} task={task} invoice={invoice} lines={lines}
        reload={reload} onProposal={onProposal} />)}
      {tasks.items.length > 0 && tasks.controls}
    </>}
    {invoice.status === "committed" && <>
      <p role="status">Hóa đơn đã được ghi nhận vào sổ mua hàng.</p>
      <button type="button" onClick={() => setVoiding(!voiding)}>Hủy ghi nhận</button>
      {voiding && <Editor title="Hủy ghi nhận hóa đơn" action="Xác nhận hủy ghi nhận" onSave={async form => {
        if (!window.confirm("Hủy ghi nhận hóa đơn? Dữ liệu và lịch sử vẫn được lưu.")) return;
        await api(path + "/void", "POST", { confirm: true, reason: value(form.get("reason")).trim() }, invoice.version, crypto.randomUUID());
        setVoiding(false);
        reload();
      }}>
        <label>Lý do hủy ghi nhận<textarea name="reason" maxLength={1000} required /></label>
      </Editor>}
    </>}
    {invoice.status === "voided" && <p>Lý do hủy ghi nhận: {value(invoice.void_reason)}</p>}
    {evidence.length > 0 && <ul aria-label="Bằng chứng đã xác nhận">{evidence.map(entry =>
      <li key={entry.id}><a href={"/api/assets/" + value(entry.asset_id) + "/content"} target="_blank" rel="noreferrer">
        Ảnh nguồn {value(entry.source_id)}
      </a></li>)}</ul>}
    {(error || tasks.error) && <p role="alert">{error || tasks.error}</p>}
  </section>;
}
