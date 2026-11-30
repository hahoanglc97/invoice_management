import { useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Picker, type Api } from "./businessUi";
import { Icon } from "./Icon";

type Row = Record<string, string | null>;
type Page = { items: Row[]; next_cursor: string | null };
type DashboardData = { total_amount: string; invoice_count: number; supplier_count: number; product_count: number;
  pending_reviews: number; failed_jobs: number; daily: Row[]; recent: Row[] };
const invoiceFields = [["invoice_date", "Ngày mua"], ["invoice_number", "Số hóa đơn"],
  ["supplier_name", "Nhà cung cấp"], ["total_amount", "Tổng tiền (VND)"]];
const itemFields = [...invoiceFields.slice(0, 3), ["product_name", "Sản phẩm"], ["variant", "Biến thể"],
  ["base_unit", "ĐVT"], ["base_quantity", "Số lượng"], ["net_amount", "Tiền (VND)"], ["effective_unit_price", "Đơn giá (VND)"]];

function InvoiceTable({ rows, items = false }: { rows: Row[]; items?: boolean }) {
  if (!rows.length) return <p className="empty-note">Không có dữ liệu mua hàng đã ghi nhận.</p>;
  const fields = items ? itemFields : invoiceFields;
  return <div className="report-table"><table><thead><tr>
    {fields.map(([key, label]) => <th key={key} scope="col">{label}</th>)}<th scope="col">Hóa đơn nguồn</th>
  </tr></thead><tbody>{rows.map(row => <tr key={row.id}>
    {fields.map(([key]) => <td key={key}>{row[key] ?? "—"}</td>)}
    <td><Link to={"/hoa-don/" + (items ? row.invoice_id : row.id)}>Mở hóa đơn</Link></td>
  </tr>)}</tbody></table></div>;
}

function DailyChart({ rows }: { rows: Row[] }) {
  const amounts = rows.map(row => Number(row.total_amount));
  const max = Math.max(1, ...amounts);
  return <svg className="daily-chart" viewBox={`0 0 ${rows.length * 10} 100`}
    preserveAspectRatio="none" role="img" aria-label="Biểu đồ tiền mua theo ngày có giao dịch">
    {rows.map((row, index) => {
      const height = Math.max(1, 98 * amounts[index] / max);
      return <rect key={row.invoice_date} x={index * 10} y={100 - height} width={8} height={height}>
        <title>{row.invoice_date} · {row.total_amount} VND</title>
      </rect>;
    })}
  </svg>;
}

export function Reports({ api, dashboard = false, username }: { api: Api; dashboard?: boolean; username?: string }) {
  const [params, setParams] = useSearchParams();
  const [page, setPage] = useState<Page>();
  const [stats, setStats] = useState<DashboardData>();
  const [error, setError] = useState("");
  const query = params.toString();
  const items = params.get("view") === "items";

  useEffect(() => {
    let current = true;
    setError("");
    setPage(undefined);
    setStats(undefined);
    const path = (dashboard ? "/dashboard?" : "/reports/purchases?") + query;
    const call = dashboard ? api<DashboardData>(path).then(value => { if (current) setStats(value); }) :
      api<Page>(path).then(value => { if (current) setPage(value); });
    void call.catch((err: Error) => { if (current) setError(err.message); });
    return () => { current = false; };
  }, [api, dashboard, query]);

  function filter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const next = new URLSearchParams();
    new FormData(event.currentTarget).forEach((value, key) => { if (value) next.set(key, String(value)); });
    setParams(next);
  }

  const exportParams = new URLSearchParams(params);
  exportParams.delete("cursor");
  return <section className="reports">
    <div className="page-heading">
      <div>
        <h1>{dashboard ? "Tổng quan mua hàng" : "Báo cáo mua hàng"}</h1>
        {username && <p>Xin chào, {username}</p>}
      </div>
      {dashboard && <Link className="action-link" to="/tro-chuyen"><Icon name="plus" /> Gửi hóa đơn</Link>}
    </div>
    <form className="report-filters" key={query} onSubmit={filter}>
      <label>Từ ngày<input name="date_from" type="date" defaultValue={params.get("date_from") ?? ""} /></label>
      <label>Đến ngày<input name="date_to" type="date" defaultValue={params.get("date_to") ?? ""} /></label>
      <Picker api={api} kind="suppliers" label="Nhà cung cấp" name="supplier_id" initial={params.get("supplier_id") ?? undefined} filterActive={false} />
      <Picker api={api} kind="products" label="Sản phẩm" name="product_id" initial={params.get("product_id") ?? undefined} filterActive={false} />
      {!dashboard && <label>Hiển thị<select name="view" defaultValue={items ? "items" : "invoices"}>
        <option value="invoices">Hóa đơn</option><option value="items">Dòng mua hàng</option>
      </select></label>}
      <button type="submit">Lọc</button>
      {query && <Link to={dashboard ? "/" : "/bao-cao"}>Xóa bộ lọc</Link>}
    </form>
    {params.has("supplier_ids") && <p>Đang lọc theo các nhà cung cấp được chọn trong cuộc trò chuyện.</p>}
    {params.get("latest") === "true" && <p>Đang hiển thị các lần mua vào ngày mới nhất.</p>}
    {error && <p role="alert">{error}</p>}
    {!error && !page && !stats && <p role="status">Đang tải dữ liệu…</p>}
    {stats && <>
      <div className="dashboard-summary">
        <section className="purchase-panel" aria-labelledby="purchase-heading">
          <h2 id="purchase-heading">Đã ghi nhận</h2>
          <dl className="report-metrics purchase-metrics">
            <div className="purchase-total">
              <dt>{params.get("product_id") ? "Tiền dòng sản phẩm (VND)" : "Tổng tiền hóa đơn (VND)"}</dt>
              <dd>{stats.total_amount}</dd>
            </div>
            <div><dt>Hóa đơn</dt><dd>{stats.invoice_count}</dd></div>
            <div><dt>Nhà cung cấp</dt><dd>{stats.supplier_count}</dd></div>
            <div><dt>Sản phẩm</dt><dd>{stats.product_count}</dd></div>
          </dl>
        </section>
        <section className="report-panel review-panel" aria-labelledby="review-heading">
          <h2 id="review-heading">Theo dõi xử lý</h2>
          <p>Toàn cửa hàng</p>
          <dl className="review-metrics">
            <div><dt><Link to="/kiem-tra">Mục cần đối chiếu</Link></dt><dd>{stats.pending_reviews}</dd></div>
            <div><dt>Tác vụ xử lý lỗi</dt><dd>{stats.failed_jobs}</dd></div>
          </dl>
        </section>
      </div>
      {!!stats.daily.length && <section className="report-panel">
        <h2>Tiền mua theo ngày</h2><DailyChart rows={stats.daily} />
        <details><summary>Xem số liệu theo ngày (tối đa 90 ngày có giao dịch)</summary>
          <div className="report-table"><table><thead><tr><th scope="col">Ngày mua</th><th scope="col">Tiền (VND)</th></tr></thead><tbody>
            {stats.daily.map(day => <tr key={day.invoice_date}><td>{day.invoice_date}</td><td>{day.total_amount}</td></tr>)}
          </tbody></table></div>
        </details>
      </section>}
      <section className="report-panel">
        <div className="section-heading"><h2>Hóa đơn gần đây</h2><Link to="/hoa-don">Xem danh sách hóa đơn</Link></div>
        <InvoiceTable rows={stats.recent} />
      </section>
    </>}
    {page && <>
      <div className="report-actions">
        <a href={"/api/exports/purchases?" + new URLSearchParams([...exportParams, ["format", "csv"]])}>Tải CSV</a>
        <a href={"/api/exports/purchases?" + new URLSearchParams([...exportParams, ["format", "xlsx"]])}>Tải XLSX</a>
      </div>
      <InvoiceTable rows={page.items} items={items} />
      {params.has("cursor") && <button onClick={() => setParams(exportParams)}>Trang đầu</button>}
      {page.next_cursor && <button onClick={() => setParams(new URLSearchParams([...exportParams, ["cursor", page.next_cursor!]]))}>Trang sau</button>}
    </>}
  </section>;
}
