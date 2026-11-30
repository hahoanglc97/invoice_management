// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "../src/App";

let container: HTMLDivElement;
let root: Root;

async function renderApp() {
  await act(async () => root.render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <App />
    </MemoryRouter>,
  ));
}

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

test("restores session, visits live readiness view, and sends CSRF on sign-out", async () => {
  const identity = { username: "chủ", expires_at: "2026-11-26T00:00:00Z", csrf_token: "fixture-token" };
  const fetchApi = vi.fn(async (url: string) => {
    if (url === "/api/auth/me") return Response.json(identity);
    if (url.startsWith("/api/dashboard?")) return Response.json({ total_amount: "0", daily: [], recent: [] });
    if (url.startsWith("/api/products?") || url.startsWith("/api/suppliers?")) return Response.json({ items: [] });
    if (url === "/api/ready") return Response.json({ status: "ready" });
    if (url === "/api/auth/logout") return new Response(null, { status: 204 });
    throw new Error("Unexpected request " + url);
  });
  vi.stubGlobal("fetch", fetchApi);
  await renderApp();

  expect(container.textContent).toContain("Xin chào, chủ");
  expect(container.querySelector("h1")?.textContent).toBe("Tổng quan mua hàng");
  const toggle = container.querySelector<HTMLButtonElement>('button[aria-controls="app-navigation"]')!;
  expect(toggle.getAttribute("aria-expanded")).toBe("false");
  await act(async () => toggle.click());
  expect(toggle.getAttribute("aria-expanded")).toBe("true");
  await act(async () => container.querySelector<HTMLAnchorElement>('a[href="/trang-thai"]')!.click());
  expect(toggle.getAttribute("aria-expanded")).toBe("false");
  expect(container.querySelector('[role="status"]')?.textContent)
    .toBe("Cơ sở dữ liệu và bộ nhớ riêng đã sẵn sàng.");
  const signOut = Array.from(container.querySelectorAll("header button"))
    .find(button => button.textContent?.trim() === "Đăng xuất");
  await act(async () => signOut!.click());
  expect(container.querySelector("h1")?.textContent).toBe("Đăng nhập");
  expect(fetchApi).toHaveBeenLastCalledWith("/api/auth/logout", {
    method: "POST", headers: { "X-CSRF-Token": "fixture-token" },
  });
});

test("offers a retry when authentication service is unavailable", async () => {
  const fetchApi = vi.fn().mockResolvedValueOnce(new Response(null, { status: 503 }))
    .mockResolvedValueOnce(new Response(null, { status: 401 }));
  vi.stubGlobal("fetch", fetchApi);
  await renderApp();
  expect(container.querySelector('[role="alert"]')).toBeTruthy();
  await act(async () => container.querySelector<HTMLButtonElement>("button")!.click());
  expect(container.querySelector("h1")?.textContent).toBe("Đăng nhập");
});
