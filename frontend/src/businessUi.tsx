import { invoiceImageMime } from "./invoiceImages";
import { useCallback, useEffect, useState } from "react";

export type Row = { id: string; version?: number; [key: string]: unknown };
type Page = { items: Row[]; next_cursor: string | null };
export type Input = Record<string, unknown>;
export type Api = <T>(url: string, method?: string, body?: Input | File | FormData, version?: number, requestKey?: string) => Promise<T>;
export const value = (entry: unknown) => entry === null || entry === undefined ? "" : String(entry);
export const numberLabel = (entry: unknown) => value(entry).replace(/(\.\d*?)0+$/, "$1").replace(/\.$/, "");
export function useBusinessApi(csrf: string, onExpired: () => void): Api {
  return useCallback<Api>(async (url, method = "GET", body, version, requestKey) => {
    const headers: Record<string, string> = {};
    if (method !== "GET") headers["X-CSRF-Token"] = csrf;
    if (version !== undefined) headers["If-Match"] = '"' + version + '"';
    if (requestKey) headers["Idempotency-Key"] = requestKey;
    if (body && !(body instanceof FormData)) headers["Content-Type"] = body instanceof File ? invoiceImageMime(body) : "application/json";
    const payload = body instanceof File || body instanceof FormData ? body : body && JSON.stringify(body);
    const response = await fetch("/api" + url, { method, headers, body: payload });
    if (response.status === 401) onExpired();
    if (!response.ok) {
      const detail = await response.json().catch(() => null);
      throw new Error(detail?.error?.message ?? "Không thể xử lý yêu cầu.");
    }
    return response.status === 204 ? undefined : response.json();
  }, [csrf, onExpired]);
}

export function message(error: unknown) {
  return error instanceof Error ? error.message : "Không thể xử lý yêu cầu.";
}

export function usePage(api: Api, url: string, revision = 0) {
  const [cursor, setCursor] = useState<string[]>([]);
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const current = cursor.at(-1);
  useEffect(() => { setCursor([]); }, [url]);
  useEffect(() => {
    let live = true;
    setLoading(true);
    setError("");
    setPage(null);
    api<Page>(url + (current ? (url.includes("?") ? "&" : "?") + "cursor=" + current : ""))
      .then(data => { if (live) setPage(data); })
      .catch(error => { if (live) setError(message(error)); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [url, current, revision]);
  const controls = <div className="pager">
    <button type="button" disabled={!cursor.length || loading} onClick={() => setCursor(cursor.slice(0, -1))}>Trang trước</button>
    <button type="button" disabled={!page?.next_cursor || loading} onClick={() => setCursor([...cursor, page!.next_cursor!])}>Trang sau</button>
  </div>;
  return { items: page?.items ?? [], loading, error, controls };
}
export function Picker({ api, kind, label, name, initial, onPick, fixed, filterActive = true }: {
  api: Api; kind: "products" | "suppliers"; label: string; name: string; initial?: string;
  onPick?: (id: string) => void; fixed?: Row; filterActive?: boolean;
}) {
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState(initial ?? "");
  const [chosen, setChosen] = useState<Row | undefined>(fixed);
  const page = usePage(api, "/" + kind + "?limit=20&q=" + encodeURIComponent(query) + (filterActive ? "&active=true" : ""));
  useEffect(() => {
    let live = true;
    if (initial && !fixed) api<Row>("/" + kind + "/" + initial).then(entry => { if (live) setChosen(entry); }).catch(() => {});
    return () => { live = false; };
  }, [initial, kind]);
  const options = chosen && !page.items.some(entry => entry.id === chosen.id) ? [chosen, ...page.items] : page.items;
  return <div className="picker">
    <label>Tìm {label.toLowerCase()}<input value={query} onChange={event => setQuery(event.target.value)} maxLength={200} /></label>
    <label>{label}<select name={name} value={selected} onChange={event => {
      const id = event.target.value;
      setSelected(id);
      setChosen(options.find(entry => entry.id === id));
      onPick?.(id);
    }}>
      <option value="">Chưa chọn</option>
      {selected && !options.some(entry => entry.id === selected) && <option value={selected}>{selected}</option>}
      {options.map(entry => <option key={entry.id} value={entry.id}>
        {[entry.canonical_name ?? entry.name, entry.brand, entry.variant, entry.net_content && numberLabel(entry.net_content),
          entry.content_unit].map(value).filter(Boolean).join(" · ")}
      </option>)}
    </select></label>
    {page.error && <p role="alert">{page.error}</p>}
    {page.controls}
  </div>;
}
