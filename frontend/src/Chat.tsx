import { invoiceImageAccept, invoiceImageMime, invoiceImagePreview, isHeic } from "./invoiceImages";
import { useEffect, useRef, useState, type ChangeEvent, type DragEvent, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import type { Api } from "./businessUi";

type Session = { id: string; title: string; updated_at: string };
type PreviewLine = { line_number: number; product_name: string | null; quantity: string | null; base_unit: string | null; amount: string | null };
type Invoice = { id: string; invoice_number: string | null; invoice_date: string | null; status: string; version: number;
  blockers: number; total_amount?: string | null; items?: PreviewLine[] };
type Review = { id: string; question: string; severity: string; candidates: unknown[] };
type ImageReference = { id: string; content_url: string; original_filename?: string; page_number?: number; bbox?: [number, number, number, number] };
type Answer = { task_id: string; question: string; value?: Record<string, unknown>; reason?: string; display?: string };
type QueryResult = { columns: string[]; rows: string[][]; link: string | null; truncated: boolean };
type Message = {
  id: string; sequence: number; role: "user" | "assistant"; body: string; status: "complete" | "pending" | "failed";
  attachments: ImageReference[]; evidence: ImageReference[]; invoices: Invoice[];
  metadata: { proposal?: { version: number; answers: Answer[] }; applied?: boolean; query_result?: QueryResult };
};
type Inbox = { items: Message[]; next_before: number | null };
type Reply = { assistant_message_id: string; stream_url: string };
type Scope = { invoice: Invoice; tasks: Review[]; selected: string[] };

const labels: Record<string, string> = {
  uploaded: "Chờ xử lý", processing: "Đang xử lý", needs_review: "Cần đối chiếu",
  ready: "Sẵn sàng ghi nhận", committed: "Đã ghi nhận", failed: "Xử lý thất bại", voided: "Đã hủy ghi nhận",
};

function problem(error: unknown) {
  return error instanceof Error ? error.message : "Không thể xử lý yêu cầu.";
}

function decimalText(raw: string | null | undefined) {
  return raw?.replace(/(\.\d*?)0+$/, "$1").replace(/\.$/, "") ?? "";
}

function answerLabel(answer: Answer) {
  if (answer.reason) return answer.reason;
  if (answer.display) return answer.display;
  const patch = answer.value ?? {};
  if (patch.monetary_scale === "1000") return "Giá ghi theo nghìn đồng";
  if (patch.monetary_scale === "1") return "Giá ghi theo đồng";
  if (patch.invoice_date) return "Ngày: " + patch.invoice_date;
  if (patch.supplier_id) return "Nhà cung cấp đã khớp tên";
  if (patch.raw_quantities) return "Áp dụng quy cách đã khớp cho số lượng đã nhập";
  return "Giá trị đã nhận diện";
}

function candidateLabel(candidate: unknown) {
  if (typeof candidate === "string") return candidate;
  if (!candidate || typeof candidate !== "object") return "";
  const record = candidate as Record<string, unknown>;
  return [record.canonical_name ?? record.raw_product_name ?? record.name ?? record.invoice_number,
    record.variant, record.net_content, record.content_unit].filter(value => typeof value === "string").join(" ");
}

function SourceViewer({ source, close }: { source: ImageReference; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [size, setSize] = useState<[number, number]>();
  useEffect(() => { dialog.current?.showModal(); }, []);
  const label = source.original_filename ?? "Trang " + source.page_number;
  return <dialog ref={dialog} className="chat-viewer" onCancel={close} aria-label="Ảnh hóa đơn gốc">
    <div className="chat-viewer-header"><strong>{label}</strong><button type="button" onClick={close}>Đóng ảnh</button></div>
    <div className="chat-viewer-frame">
      <img src={invoiceImagePreview(source.content_url)} alt={label} onLoad={event => setSize([
        event.currentTarget.naturalWidth, event.currentTarget.naturalHeight,
      ])} />
      {size && source.bbox && <svg aria-label="Vùng nguồn" role="img" viewBox={`0 0 ${size[0]} ${size[1]}`}>
        <rect x={source.bbox[0]} y={source.bbox[1]} width={source.bbox[2] - source.bbox[0]}
          height={source.bbox[3] - source.bbox[1]} fill="none" stroke="#d45122" strokeWidth="3" vectorEffect="non-scaling-stroke" />
      </svg>}
    </div>
    <a href={source.content_url} target="_blank" rel="noreferrer">Mở ảnh gốc</a>
  </dialog>;
}

function Preview({ file }: { file: File }) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    const local = URL.createObjectURL(file);
    setUrl(local);
    return () => URL.revokeObjectURL(local);
  }, [file]);
  return url ? <img src={url} alt="" /> : null;
}

export function Chat({ api }: { api: Api }) {
  const { id } = useParams();
  const navigate = useNavigate();
  const [sessions, setSessions] = useState<Session[]>([]);
  const [nextSession, setNextSession] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [creating, setCreating] = useState(false);
  const [title, setTitle] = useState("");

  async function loadSessions(offset = 0) {
    try {
      const result = await api<{ items: Session[]; next_offset: number | null }>("/chat/sessions?offset=" + offset);
      setSessions(previous => offset ? [...previous, ...result.items.filter(item => !previous.some(old => old.id === item.id))] : result.items);
      setNextSession(result.next_offset);
    } catch (error) { setError(problem(error)); }
  }
  useEffect(() => { void loadSessions(); }, [id]);

  async function start() {
    setError("");
    setCreating(true);
    try {
      const session = await api<Session>("/chat/sessions", "POST", title.trim() ? { title } : {});
      setTitle("");
      navigate("/tro-chuyen/" + session.id);
    } catch (error) { setError(problem(error)); }
    finally { setCreating(false); }
  }

  return <div className="chat-layout">
    <aside className="chat-sidebar" aria-label="Danh sách cuộc trò chuyện">
      <label>Tên cuộc trò chuyện<input value={title} onChange={event => setTitle(event.target.value)}
        maxLength={120} /></label>
      <button type="button" onClick={() => void start()} disabled={creating}>Cuộc trò chuyện mới</button>
      {error && <p role="alert">{error}</p>}
      <ul>{sessions.map(session => <li key={session.id}>
        <Link to={"/tro-chuyen/" + session.id} aria-current={session.id === id ? "page" : undefined}>
          {session.title} <small>{new Date(session.updated_at).toLocaleString("vi-VN", { timeZone: "Asia/Ho_Chi_Minh" })}</small>
        </Link>
      </li>)}</ul>
      {nextSession !== null && <button type="button" onClick={() => void loadSessions(nextSession)}>Xem thêm cuộc trò chuyện</button>}
    </aside>
    {id ? <Conversation key={id} api={api} id={id} changed={() => void loadSessions()} />
      : <section className="chat-empty"><h1>Trò chuyện về hóa đơn</h1><p>Chọn một cuộc trò chuyện để xem hoặc gửi hóa đơn.</p></section>}
  </div>;
}

function Conversation({ api, id, changed }: { api: Api; id: string; changed: () => void }) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [older, setOlder] = useState<number | null>(null);
  const [text, setText] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [grouping, setGrouping] = useState("");
  const [consent, setConsent] = useState(false);
  const [hosted, setHosted] = useState(false);
  const [scope, setScope] = useState<Scope>();
  const [source, setSource] = useState<ImageReference>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<{ id: string; text: string }>();
  const keys = useRef(new Map<string, string>());
  const stream = useRef<EventSource | null>(null);
  const root = "/chat/sessions/" + id;
  const live = useRef(true);

  function requestKey(context: string) {
    const existing = keys.current.get(context);
    if (existing) return existing;
    const key = crypto.randomUUID();
    keys.current.set(context, key);
    return key;
  }

  async function refresh(before?: number) {
    try {
      const page = await api<Inbox>(root + "/messages" + (before ? "?before=" + before : ""));
      if (!live.current) return [];
      setMessages(previous => {
        const all = new Map((before ? previous : previous.filter(item => item.sequence < (page.items[0]?.sequence ?? 0)))
          .map(item => [item.id, item]));
        page.items.forEach(item => all.set(item.id, item));
        return [...all.values()].sort((a, b) => a.sequence - b.sequence);
      });
      if (before) setOlder(page.next_before);
      return page.items;
    } catch (error) {
      if (live.current) setError(problem(error));
      return [];
    }
  }

  function watch(reply: Reply) {
    stream.current?.close();
    const events = new EventSource(reply.stream_url);
    stream.current = events;
    setPreview({ id: reply.assistant_message_id, text: "" });
    events.addEventListener("reset", () => setPreview({ id: reply.assistant_message_id, text: "" }));
    events.addEventListener("delta", event => {
      const part: { text: string } = JSON.parse(event.data);
      setPreview(previous => previous?.id === reply.assistant_message_id
        ? { id: previous.id, text: previous.text + part.text } : previous);
    });
    events.addEventListener("progress", () => void refresh());
    function done() {
      events.close();
      if (stream.current === events) void refresh().then(() => {
        if (stream.current === events) setPreview(undefined);
      });
    }
    events.addEventListener("final", done);
    events.addEventListener("failed", done);
    // EventSource reconnects after a bounded stream or a transport interruption.
  }

  useEffect(() => {
    live.current = true;
    void api<Inbox>(root + "/messages").then(page => {
      if (!live.current) return;
      setMessages(page.items);
      setOlder(page.next_before);
      const pending = [...page.items].reverse().find(item => item.role === "assistant" && item.status === "pending");
      if (pending) watch({ assistant_message_id: pending.id, stream_url: "/api" + root + "/stream?message_id=" + pending.id });
    }).catch(error => { if (live.current) setError(problem(error)); });
    return () => { live.current = false; stream.current?.close(); };
  }, [id]);

  useEffect(() => {
    if (!messages.some(message => message.invoices.some(invoice => ["uploaded", "processing"].includes(invoice.status)))) return;
    const timer = window.setInterval(() => void refresh(), 3500);
    return () => window.clearInterval(timer);
  }, [messages]);

  function draftChanged() { keys.current.delete("send"); }

  function addFiles(input: FileList | null) {
    if (!input?.length) return;
    const matches = [...input].filter(file => ["image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"].includes(invoiceImageMime(file)));
    if (matches.length !== input.length || matches.length + files.length > 10) {
      setError("Chỉ chọn tối đa 10 ảnh JPEG, PNG, WebP hoặc HEIC/HEIF.");
      return;
    }
    setScope(undefined);
    setFiles(previous => [...previous, ...matches]);
    setGrouping("");
    setError("");
    draftChanged();
  }

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || (!text.trim() && !files.length)) return;
    setBusy(true);
    setError("");
    try {
      let reply: Reply;
      if (files.length) {
        if (files.length > 1 && !grouping) throw new Error("Hãy xác nhận cách nhóm ảnh.");
        const body = new FormData();
        files.forEach(file => body.append("files", file));
        const ordered = files.map((_, file_index) => ({ file_index }));
        body.append("groups", JSON.stringify({ groups: grouping === "split" ? ordered.map(page => [page]) : [ordered],
          vision_consent: consent }));
        body.append("text", text);
        const result = await api<{ chat: Reply }>("/assets/upload?chat_session_id=" + id, "POST", body, undefined, requestKey("send"));
        reply = result.chat;
      } else {
        reply = await api<Reply>(root + "/messages", "POST", {
          text, hosted_query: hosted && !scope, invoice_id: scope?.invoice.id, invoice_version: scope?.invoice.version, review_task_ids: scope?.selected ?? [],
        }, undefined, requestKey("send"));
      }
      setText("");
      setFiles([]);
      setGrouping("");
      setConsent(false);
      setHosted(false);
      setScope(undefined);
      draftChanged();
      if (live.current) {
        await refresh();
        watch(reply);
        changed();
      }
    } catch (error) { setError(problem(error)); }
    finally { setBusy(false); }
  }

  async function query(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const values = new FormData(form);
    const name = String(values.get("tool"));
    const title = (form.elements.namedItem("tool") as HTMLSelectElement).selectedOptions[0].text;
    values.delete("tool");
    const args = Object.fromEntries([...values].filter(([, value]) => String(value).trim()));
    const context = JSON.stringify([name, args]);
    setBusy(true);
    setError("");
    try {
      const reply = await api<Reply>(root + "/messages", "POST", { text: title, query: { name, arguments: args } },
        undefined, requestKey(context));
      keys.current.delete(context);
      if (live.current) {
        await refresh();
        watch(reply);
        changed();
      }
    } catch (error) { setError(problem(error)); }
    finally { setBusy(false); }
  }

  async function selectInvoice(invoice: Invoice) {
    setError("");
    try {
      const [reviews, current] = await Promise.all([
        api<{ items: Review[] }>("/reviews?invoice_id=" + invoice.id),
        api<Invoice>("/invoices/" + invoice.id),
      ]);
      setScope({ invoice: current, tasks: reviews.items, selected: [] });
      draftChanged();
    } catch (error) { setError(problem(error)); }
  }

  async function confirm(message: Message, commit: boolean) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const context = message.id + ":" + commit;
      const reply = await api<Reply>(root + "/messages/" + message.id + "/confirm", "POST", {
        commit_when_ready: commit,
      }, undefined, requestKey(context));
      keys.current.delete(context);
      if (live.current) { await refresh(); watch(reply); changed(); }
    } catch (error) { setError(problem(error)); }
    finally { setBusy(false); }
  }

  async function retry(invoice: Invoice) {
    setError("");
    try {
      const key = "retry:" + invoice.id + ":" + invoice.version;
      await api("/invoices/" + invoice.id + "/retry", "POST", { vision_consent: false }, invoice.version, requestKey(key));
      keys.current.delete(key);
      await refresh();
    } catch (error) { setError(problem(error)); }
  }

  const fileInput = (event: ChangeEvent<HTMLInputElement>) => {
    addFiles(event.target.files);
    event.target.value = "";
  };
  const drop = (event: DragEvent) => {
    event.preventDefault();
    if (!busy) addFiles(event.dataTransfer.files);
  };
  return <section className="chat-conversation" aria-label="Cuộc trò chuyện">
    <h1>Trò chuyện về hóa đơn</h1>
    {older !== null && <button type="button" onClick={() => void refresh(older)}>Xem tin nhắn cũ hơn</button>}
    <div className="chat-messages" role="log" aria-label="Tin nhắn">
      {messages.map(message => {
        const current = preview?.id === message.id ? preview : undefined;
        return <article key={message.id} className={"chat-message " + message.role}>
          <strong>{message.role === "user" ? "Bạn" : "Trợ lý hóa đơn"}</strong>
          <p>{current?.text || message.body}</p>
          {message.attachments.length > 0 && <div className="chat-attachments">{message.attachments.map(attachment =>
            <button type="button" key={attachment.id} onClick={() => setSource(attachment)}>
              <img src={invoiceImagePreview(attachment.content_url)} alt={attachment.original_filename} loading="lazy" />
            </button>)}</div>}
          {message.role === "assistant" && message.invoices.length > 0 && <div className="chat-invoices">
            {message.invoices.map(invoice => <section key={invoice.id} className="chat-invoice-card">
              <Link to={"/hoa-don/" + invoice.id}>Hóa đơn {invoice.invoice_number ?? "chưa có số"}</Link>
              <small>{labels[invoice.status]}{invoice.blockers ? " · " + invoice.blockers + " mục bắt buộc" : ""}</small>
              {invoice.invoice_date && <small>{invoice.invoice_date}</small>}
              {invoice.total_amount != null && <p>Tổng tiền: {decimalText(invoice.total_amount)} VND</p>}
              {!!invoice.items?.length && <table className="chat-purchase-preview">
                <caption>Tối đa 5 dòng đầu của hóa đơn</caption>
                <thead><tr><th>Sản phẩm</th><th>Số lượng</th><th>Tiền (VND)</th></tr></thead>
                <tbody>{invoice.items.map(item => <tr key={item.line_number}>
                  <td>{item.product_name ?? "Chưa có tên"}</td>
                  <td>{[decimalText(item.quantity), item.base_unit].filter(Boolean).join(" ")}</td>
                  <td>{decimalText(item.amount)}</td>
                </tr>)}</tbody>
              </table>}
              {["ready", "needs_review"].includes(invoice.status) &&
                <button type="button" onClick={() => void selectInvoice(invoice)}>Xem mục đối chiếu</button>}
              {invoice.status === "failed" && <button type="button" onClick={() => void retry(invoice)}>Xử lý lại ảnh</button>}
            </section>)}
          </div>}
          {message.evidence.length > 0 && <div className="chat-sources">{message.evidence.map(entry =>
            <button key={entry.id} type="button" onClick={() => setSource(entry)}>Ảnh nguồn · Trang {entry.page_number}</button>)}</div>}
          {message.metadata.query_result && <div className="report-table">
            {!!message.metadata.query_result.rows.length && <table>
              <thead><tr>{message.metadata.query_result.columns.map(column => <th key={column} scope="col">{column}</th>)}</tr></thead>
              <tbody>{message.metadata.query_result.rows.map((row, index) => <tr key={index}>
                {row.map((cell, column) => <td key={column}>{cell}</td>)}</tr>)}</tbody>
            </table>}
            {message.metadata.query_result.truncated && <p>Kết quả hiển thị một phần.</p>}
            {message.metadata.query_result.link && <Link to={message.metadata.query_result.link}>Xem dữ liệu nguồn</Link>}
          </div>}
          {message.metadata.proposal && <div className="chat-proposal">
            <ul>{message.metadata.proposal.answers.map(answer => <li key={answer.task_id}>{answer.question} <strong>{answerLabel(answer)}</strong></li>)}</ul>
            {message.metadata.applied ? <small>Đã áp dụng</small> : <>
              <button type="button" disabled={busy} onClick={() => void confirm(message, false)}>Áp dụng câu trả lời</button>{" "}
              <button type="button" disabled={busy} onClick={() => void confirm(message, true)}>Áp dụng và ghi nhận nếu đủ điều kiện</button>
            </>}
          </div>}
        </article>;
      })}
    </div>
    {scope && <section className="chat-scope" aria-label="Hóa đơn đang đối chiếu">
      <strong>Đang đối chiếu hóa đơn {scope.invoice.invoice_number ?? scope.invoice.id.slice(0, 8)}</strong>{" "}
      <button type="button" onClick={() => { setScope(undefined); draftChanged(); }}>Bỏ chọn hóa đơn</button>
      {scope.tasks.map(task => {
        const suggestions = task.candidates.slice(0, 4).map(candidateLabel).filter(Boolean);
        return <div key={task.id}>
          <label><input type="checkbox" checked={scope.selected.includes(task.id)} onChange={event => {
            setScope({ ...scope, selected: event.target.checked ? [...scope.selected, task.id] : scope.selected.filter(key => key !== task.id) });
            draftChanged();
          }} /> {task.question}</label>
          {suggestions.length > 0 && <small>Gợi ý: {suggestions.join(" · ")}</small>}
        </div>;
      })}
      <div className="chat-sources">
        <button type="button" onClick={() => { setText("Giá ghi theo nghìn đồng"); draftChanged(); }}>Giá theo nghìn đồng</button>
        <button type="button" onClick={() => { setText("Đơn vị là thùng"); draftChanged(); }}>Đơn vị thùng</button>
      </div>
    </section>}
    {!scope && !files.length && <details>
      <summary>Tra cứu mua hàng theo bộ lọc</summary>
      <form className="report-filters" onSubmit={event => void query(event)}>
        <label>Tra cứu<select name="tool">
          <option value="get_purchase_summary">Tổng hợp mua hàng</option>
          <option value="get_purchase_history">Lịch sử mua sản phẩm</option>
          <option value="get_latest_purchase_prices">Giá mua mới nhất</option>
          <option value="compare_supplier_prices">So sánh giá theo nhà cung cấp</option>
        </select></label>
        <label>Tên sản phẩm chính xác<input name="product_name" maxLength={200} /></label>
        <label>Tên nhà cung cấp chính xác<input name="supplier_name" maxLength={200} /></label>
        <label>Từ ngày<input type="date" name="date_from" /></label>
        <label>Đến ngày<input type="date" name="date_to" /></label>
        <button type="submit" disabled={busy}>Tra cứu</button>
      </form>
    </details>}
    <form className="chat-composer" onSubmit={event => void send(event)} onDragOver={event => event.preventDefault()} onDrop={drop}>
      <label>Tin nhắn<textarea rows={2} maxLength={hosted && !scope && !files.length ? 1000 : 4000} value={text} disabled={busy}
        onChange={event => { setText(event.target.value); draftChanged(); }} /></label>
      <div className="chat-files">
        <label>Chọn hoặc kéo ảnh<input type="file" accept={invoiceImageAccept} multiple onChange={fileInput} disabled={busy} /></label>
        <label>Chụp ảnh<input type="file" accept="image/*" capture="environment" onChange={fileInput} disabled={busy} /></label>
      </div>
      {files.length > 0 && <ol className="chat-previews">{files.map((file, index) => <li key={index}>
        {!isHeic(file) && <Preview file={file} />}{file.name}
        <button type="button" disabled={index === 0 || busy} aria-label={"Đưa ảnh " + (index + 1) + " lên"} onClick={() => {
          setFiles(previous => previous.map((entry, position) => position === index ? previous[index - 1] :
            position === index - 1 ? previous[index] : entry)); draftChanged();
        }}>Lên</button>
        <button type="button" disabled={busy} aria-label={"Bỏ ảnh " + (index + 1)} onClick={() => {
          setFiles(previous => previous.filter((_, position) => index !== position)); draftChanged();
        }}>Bỏ</button>
      </li>)}</ol>}
      {files.length > 1 && <label>Cách nhóm ảnh<select value={grouping} required onChange={event => { setGrouping(event.target.value); draftChanged(); }}>
        <option value="">Chọn cách nhóm</option><option value="one">Một hóa đơn theo thứ tự trên</option><option value="split">Mỗi ảnh một hóa đơn</option>
      </select></label>}
      {files.length > 0 && <label><input type="checkbox" checked={consent} onChange={event => { setConsent(event.target.checked); draftChanged(); }} />
        Cho phép gửi vùng ảnh cần thiết cho OpenAI khi cấu hình máy chủ cho phép
      </label>}
      {!scope && !files.length && <label><input type="checkbox" checked={hosted}
        onChange={event => { setHosted(event.target.checked); draftChanged(); }} />
        Cho phép gửi câu hỏi đã lọc sang OpenAI để chọn công cụ tra cứu
      </label>}
      {error && <p role="alert">{error}</p>}
      <button type="submit" disabled={busy || (hosted && !scope && !files.length && text.length > 1000) || (!text.trim() && !files.length)}>Gửi tin nhắn</button>
    </form>
    {source && <SourceViewer key={source.id} source={source} close={() => setSource(undefined)} />}
  </section>;
}
