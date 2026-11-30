import { type FormEvent, lazy, Suspense, useCallback, useEffect, useState } from "react";
import { Link, Navigate, NavLink, Route, Routes } from "react-router-dom";
import { useBusinessApi } from "./businessUi";
import { Icon } from "./Icon";
import { Reports } from "./Reports";

const loadExplorer = () => import("./Explorer");
const Catalog = lazy(() => loadExplorer().then(({ Catalog }) => ({ default: Catalog })));
const InvoiceDetail = lazy(() => loadExplorer().then(({ InvoiceDetail }) => ({ default: InvoiceDetail })));
const InvoiceList = lazy(() => loadExplorer().then(({ InvoiceList }) => ({ default: InvoiceList })));
const PurchaseList = lazy(() => loadExplorer().then(({ PurchaseList }) => ({ default: PurchaseList })));
const ReviewCenter = lazy(() => loadExplorer().then(({ ReviewCenter }) => ({ default: ReviewCenter })));
const Chat = lazy(() => import("./Chat").then(({ Chat }) => ({ default: Chat })));
const Operations = lazy(() => import("./Operations").then(({ Operations }) => ({ default: Operations })));

const navigation = [
  [["/", "Trang chủ", "home"], ["/tro-chuyen", "Trò chuyện", "chat"], ["/hoa-don", "Hóa đơn", "receipt"],
    ["/kiem-tra", "Cần kiểm tra", "check"]],
  [["/dong-mua-hang", "Dòng mua hàng", "list"], ["/san-pham", "Sản phẩm", "box"],
    ["/nha-cung-cap", "Nhà cung cấp", "truck"], ["/bao-cao", "Báo cáo", "chart"]],
  [["/cai-dat", "Cài đặt", "settings"], ["/trang-thai", "Trạng thái", "status"]],
] as const;

type Session = { username: string; expires_at: string; csrf_token: string };
type SessionState = "loading" | "unavailable" | Session | null;

const retryMessage = "Không thể kết nối. Vui lòng thử lại.";
const expiredMessage = "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.";

function ServiceStatus() {
  const [status, setStatus] = useState<"loading" | "ready" | "unavailable">("loading");

  async function refresh(signal?: AbortSignal) {
    setStatus("loading");
    try {
      const response = await fetch("/api/ready", { signal });
      if (!signal?.aborted) setStatus(response.ok ? "ready" : "unavailable");
    } catch {
      if (!signal?.aborted) setStatus("unavailable");
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    void refresh(controller.signal);
    return () => controller.abort();
  }, []);

  return (
    <section aria-labelledby="status-heading">
      <h1 id="status-heading">Trạng thái hệ thống</h1>
      <p role="status">
        {status === "ready" ? "Cơ sở dữ liệu và bộ nhớ riêng đã sẵn sàng."
          : status === "loading" ? "Đang kiểm tra…" : "Hệ thống chưa sẵn sàng."}
      </p>
      <button type="button" disabled={status === "loading"} onClick={() => void refresh()}>
        Kiểm tra lại
      </button>
    </section>
  );
}

export function App() {
  const [session, setSession] = useState<SessionState>("loading");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);

  async function loadSession(signal?: AbortSignal) {
    setSession("loading");
    try {
      const response = await fetch("/api/auth/me", { signal });
      if (signal?.aborted) return;
      if (response.ok) {
        const identity: Session = await response.json();
        if (!signal?.aborted) setSession(identity);
      } else {
        setSession(response.status === 401 ? null : "unavailable");
      }
    } catch {
      if (!signal?.aborted) setSession("unavailable");
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    void loadSession(controller.signal);
    return () => controller.abort();
  }, []);

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: fields.get("username"), password: fields.get("password") }),
      });
      if (response.ok) {
        setSession(await response.json() as Session);
      } else if (response.status === 401) {
        setError("Tên đăng nhập hoặc mật khẩu không đúng.");
      } else if (response.status === 429) {
        setError("Bạn đã thử đăng nhập nhiều lần. Vui lòng thử lại sau.");
      } else {
        setError(retryMessage);
      }
    } catch {
      setError(retryMessage);
    } finally {
      setBusy(false);
    }
  }

  async function signOut(identity: Session) {
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/auth/logout", {
        method: "POST",
        headers: { "X-CSRF-Token": identity.csrf_token },
      });
      if (response.status === 204 || response.status === 401) {
        setMenuOpen(false);
        setSession(null);
        if (response.status === 401) setError(expiredMessage);
      } else {
        setError(retryMessage);
      }
    } catch {
      setError(retryMessage);
    } finally {
      setBusy(false);
    }
  }

  const onExpired = useCallback(() => {
    setSession(null);
    setError(expiredMessage);
  }, []);
  const businessApi = useBusinessApi(typeof session === "object" && session ? session.csrf_token : "", onExpired);
  if (session === "loading") return <main><p role="status">Đang kiểm tra phiên đăng nhập…</p></main>;

  if (session === "unavailable") {
    return <main><p role="alert">{retryMessage}</p><button onClick={() => void loadSession()}>Thử lại</button></main>;
  }

  if (session === null) {
    return (
      <main className="login">
        <div className="brand"><span className="brand-mark"><Icon name="receipt" /></span> Sổ nhập hàng</div>
        <h1>Đăng nhập</h1>
        <p>Đăng nhập để quản lý hóa đơn mua hàng của cửa hàng.</p>
        <form onSubmit={signIn}>
          <label htmlFor="username">Tên đăng nhập</label>
          <input id="username" name="username" autoComplete="username" spellCheck={false} required maxLength={80} />
          <label htmlFor="password">Mật khẩu</label>
          <input id="password" name="password" type="password" autoComplete="current-password" required maxLength={256} />
          {error && <p role="alert">{error}</p>}
          <button type="submit" disabled={busy}>{busy ? "Đang đăng nhập…" : "Đăng nhập"}</button>
        </form>
      </main>
    );
  }

  return (
    <div className="workspace">
      <a className="skip-link" href="#main">Đến nội dung chính</a>
      <header className="app-sidebar">
        <Link className="brand" to="/" onClick={() => setMenuOpen(false)}>
          <span className="brand-mark"><Icon name="receipt" /></span> Sổ nhập hàng
        </Link>
        <button className="menu-toggle" type="button" aria-expanded={menuOpen} aria-controls="app-navigation"
          onClick={() => setMenuOpen(!menuOpen)}><Icon name="menu" /> Điều hướng</button>
        <nav id="app-navigation" className={menuOpen ? "app-nav is-open" : "app-nav"} aria-label="Điều hướng chính">
          {navigation.map(group => <ul key={group[0][0]}>
            {group.map(([path, label, icon]) => <li key={path}>
              <NavLink to={path} end={path === "/"} onClick={() => setMenuOpen(false)}>
                <Icon name={icon} /> {label}
              </NavLink>
            </li>)}
          </ul>)}
        </nav>
        <button className="sign-out" type="button" disabled={busy} onClick={() => void signOut(session)}>
          <Icon name="exit" /> Đăng xuất
        </button>
      </header>
      <main id="main" tabIndex={-1} className="app-main">
        {error && <p role="alert">{error}</p>}
        <Suspense fallback={<p role="status">Đang tải trang…</p>}><Routes>
          <Route path="/" element={<Reports key="dashboard" api={businessApi} dashboard username={session.username} />} />
          <Route path="/bao-cao" element={<Reports key="reports" api={businessApi} />} />
          <Route path="/tro-chuyen" element={<Chat api={businessApi} />} />
          <Route path="/tro-chuyen/:id" element={<Chat api={businessApi} />} />
          <Route path="/hoa-don" element={<InvoiceList api={businessApi} />} />
          <Route path="/hoa-don/:id" element={<InvoiceDetail api={businessApi} />} />
          <Route path="/dong-mua-hang" element={<PurchaseList api={businessApi} />} />
          <Route path="/san-pham" element={<Catalog key="products" kind="products" api={businessApi} />} />
          <Route path="/nha-cung-cap" element={<Catalog key="suppliers" kind="suppliers" api={businessApi} />} />
          <Route path="/kiem-tra" element={<ReviewCenter api={businessApi} />} />
          <Route path="/cai-dat" element={<Operations api={businessApi} />} />
          <Route path="/trang-thai" element={<ServiceStatus />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes></Suspense>
      </main>
    </div>
  );
}
