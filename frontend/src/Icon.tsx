const paths = {
  home: "M3 10.5 12 3l9 7.5V21h-6v-6H9v6H3z",
  chat: "M4 5h16v12H9l-5 4zM8 9h8m-8 4h5",
  receipt: "M5 3h14v18l-3.5-2-3.5 2-3.5-2L5 21zM9 8h6m-6 4h6",
  list: "M4 6h2m3 0h11M4 12h2m3 0h11M4 18h2m3 0h11",
  box: "m3 7 9-4 9 4v10l-9 4-9-4zm0 0 9 4 9-4m-9 4v10",
  truck: "M3 5h11v12H3zM14 9h4l3 4v4h-7M7 17v3m10-3v3",
  check: "M8 4H5v17h14V4h-3M8 3h8v4H8zM8 14l3 3 5-6",
  chart: "M4 4v16h16M8 15v-4m5 4V7m5 8V9",
  settings: "M4 7h16M4 17h16M8 4v6m8 4v6",
  status: "M3 12h4l3-6 4 12 3-6h4",
  exit: "M10 4H4v16h6m4-12 4 4-4 4m-5-4h9",
  plus: "M12 5v14M5 12h14",
  menu: "M4 6h16M4 12h16M4 18h16",
} as const;

export function Icon({ name }: { name: keyof typeof paths }) {
  return <svg aria-hidden="true" className="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]} /></svg>;
}
