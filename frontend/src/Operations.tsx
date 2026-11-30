import { useEffect, useState, type FormEvent } from "react";
import type { Api } from "./businessUi";

type Configuration = {
  mode: string; privacy: string; text_model: string; vision_model: string; query_model: string;
  input_price: string | null; output_price: string | null; monthly_budget: string;
};
type Settings = {
  configuration: Configuration; version: number;
  budget: { settled_usd: string; reserved_usd: string; requests: number };
  processing: { status: string; count: number; oldest_seconds: number }[];
  hosted_active: number;
  last_backup: { verified_at: string } | null;
  storage: { available_bytes: number; total_bytes: number } | null;
};
const states: Record<string, string> = { queued: "Đang chờ", running: "Đang xử lý", failed: "Xử lý lỗi" };

export function Operations({ api }: { api: Api }) {
  const [settings, setSettings] = useState<Settings>();
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  async function load() {
    setError("");
    try { setSettings(await api<Settings>("/settings")); }
    catch (error) { setError((error as Error).message); }
  }
  useEffect(() => { void load(); }, []);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!settings) return;
    const fields = Object.fromEntries(new FormData(event.currentTarget));
    const changes = Object.fromEntries(Object.entries(fields)
      .map(([key, value]) => [key, value === "" && (key === "input_price" || key === "output_price") ? null : value])
      .filter(([key, value]) => settings.configuration[key as keyof Configuration] !== value));
    if (!Object.keys(changes).length) return;
    setBusy(true);
    setError("");
    setSaved(false);
    try {
      await api("/settings", "PATCH", changes, settings.version);
      await load();
      setSaved(true);
    } catch (error) { setError((error as Error).message); }
    finally { setBusy(false); }
  }

  const config = settings?.configuration;
  return <section>
    <h1>Cài đặt và vận hành</h1>
    <button type="button" disabled={busy} onClick={() => void load()}>Làm mới số liệu</button>
    {error && <p role="alert">{error}</p>}
    {saved && <p role="status">Đã lưu cài đặt.</p>}
    {settings && config && <>
      <h2>Ngân sách AI tháng này</h2>
      <dl className="report-metrics">
        <div><dt>Đã tính (USD)</dt><dd>{settings.budget.settled_usd}</dd></div>
        <div><dt>Đang giữ (USD)</dt><dd>{settings.budget.reserved_usd}</dd></div>
        <div><dt>Số yêu cầu đã ghi chi phí</dt><dd>{settings.budget.requests}</dd></div>
        <div><dt>Dung lượng trống</dt><dd>{settings.storage ? Math.floor(settings.storage.available_bytes / 1048576) + " MiB" : "Chưa xác định"}</dd></div>
      </dl>
      <p>Bản sao lưu gần nhất: {settings.last_backup ?
        new Date(settings.last_backup.verified_at).toLocaleString("vi-VN", { timeZone: "Asia/Ho_Chi_Minh" }) :
        "Chưa ghi nhận"}</p>
      <h2>Hàng đợi</h2>
      <p>Truy vấn AI đang hoạt động: {settings.hosted_active}</p>
      <ul>{settings.processing.map(job => <li key={job.status}>
        {states[job.status]} · {job.count} · Tác vụ lâu nhất {job.oldest_seconds} giây
      </li>)}</ul>
      <h2>Cấu hình AI</h2>
      <form className="editor" key={settings.version} onSubmit={event => void save(event)}>
        <fieldset disabled={busy}>
          <label>Chế độ đọc hóa đơn<select name="mode" defaultValue={config.mode}>
            <option value="ocr_only">Chỉ OCR cục bộ</option><option value="ocr_first">Ưu tiên OCR</option>
            <option value="vision_only">Chỉ đọc ảnh bằng AI</option>
          </select></label>
          <label>Quyền gửi ảnh<select name="privacy" defaultValue={config.privacy}>
            <option value="text_only">Chỉ văn bản đã lọc</option>
            <option value="allow_redacted_vision">Ảnh đã che thông tin (hiện giữ cục bộ)</option>
            <option value="allow_full_vision">Cho phép ảnh khi đồng ý theo hóa đơn</option>
          </select></label>
          <label>Mô hình đọc văn bản<input name="text_model" defaultValue={config.text_model} maxLength={120} /></label>
          <label>Mô hình đọc ảnh<input name="vision_model" defaultValue={config.vision_model} maxLength={120} /></label>
          <label>Mô hình chọn công cụ tra cứu<input name="query_model" defaultValue={config.query_model} maxLength={120} /></label>
          <label>Giá đầu vào (USD/triệu token)<input name="input_price" defaultValue={config.input_price ?? ""} inputMode="decimal" /></label>
          <label>Giá đầu ra (USD/triệu token)<input name="output_price" defaultValue={config.output_price ?? ""} inputMode="decimal" /></label>
          <label>Ngân sách tháng (USD)<input name="monthly_budget" defaultValue={config.monthly_budget} inputMode="decimal" required /></label>
        </fieldset>
        <button type="submit" disabled={busy}>Lưu cài đặt</button>
      </form>
    </>}
  </section>;
}
