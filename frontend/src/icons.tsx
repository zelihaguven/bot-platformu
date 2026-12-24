// Bot şekilleri: çizim, gözlerin yüksekliği, renk sırası (style.css, --shape-1..3).
const SHAPES: Record<string, [path: string, eyes: number, color: number]> = {
  drop: ["M12 1.5C12 1.5 20.5 9.6 20.5 14.8a8.5 8.5 0 0 1-17 0C3.5 9.6 12 1.5 12 1.5Z", 14.6, 1],
  pebble: ["M2.5 13C2 7 7 3.5 13 3.5s9.5 4.5 8.5 10.5-5.5 7-10.5 7S3 18.5 2.5 13Z", 11.5, 2],
  leaf: ["M2.5 5.5a3 3 0 0 1 3-3H13a8.5 8.5 0 0 1 8.5 8.5v7.5a3 3 0 0 1-3 3H11A8.5 8.5 0 0 1 2.5 13Z", 12, 3],
  arch: ["M3.5 19.5V11a8.5 8.5 0 0 1 17 0v8.5a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2Z", 11.5, 2],
  cloud: ["M6.5 20.5a5.5 5.5 0 0 1-1.2-10.8A7 7 0 0 1 18.7 9.9 5.4 5.4 0 0 1 17.5 20.5Z", 13.8, 3],
  diamond: [
    "M9.3 3a3.8 3.8 0 0 1 5.4 0L21 9.3a3.8 3.8 0 0 1 0 5.4L14.7 21a3.8 3.8 0 0 1-5.4 0L3 14.7a3.8 3.8 0 0 1 0-5.4Z",
    11.5,
    1,
  ],
  clover: ["M12 4.3A5 5 0 0 1 19.7 12 5 5 0 0 1 12 19.7 5 5 0 0 1 4.3 12 5 5 0 0 1 12 4.3Z", 12, 3],
  hill: ["M1.8 19C1.8 10 6.5 5 12 5s10.2 5 10.2 14a1.5 1.5 0 0 1-1.5 1.5H3.3A1.5 1.5 0 0 1 1.8 19Z", 14, 1],
};

export function Shape({ name }: { name: string }) {
  const [path, eyes, color] = SHAPES[name] ?? SHAPES.drop!;
  return (
    <svg className="shape" viewBox="0 0 24 24" aria-hidden="true">
      <g className="body">
        <path d={path} fill={`var(--shape-${color})`} />
        <g className="eyes">
          <ellipse cx="9.4" cy={eyes} rx="1.45" ry="2.1" />
          <ellipse cx="15" cy={eyes} rx="1.45" ry="2.1" />
        </g>
      </g>
    </svg>
  );
}

// Çizgi ikonlar: Tabler Icons, MIT (static/licenses.txt).
const LINES = {
  plus: ["M12 5l0 14", "M5 12l14 0"],
  home: [
    "M5 12l-2 0l9 -9l9 9l-2 0",
    "M5 12v7a2 2 0 0 0 2 2h10a2 2 0 0 0 2 -2v-7",
    "M9 21v-6a2 2 0 0 1 2 -2h2a2 2 0 0 1 2 2v6",
  ],
  person: ["M8 7a4 4 0 1 0 8 0a4 4 0 0 0 -8 0", "M6 21v-2a4 4 0 0 1 4 -4h4a4 4 0 0 1 4 4v2"],
  menu: ["M4 7h16", "M4 12h16", "M4 17h10"],
  store: [
    "M3 21l18 0",
    "M3 7v1a3 3 0 0 0 6 0v-1m0 1a3 3 0 0 0 6 0v-1m0 1a3 3 0 0 0 6 0v-1h-18l2 -4h14l2 4",
    "M5 21l0 -10.15",
    "M19 21l0 -10.15",
    "M9 21v-4a2 2 0 0 1 2 -2h2a2 2 0 0 1 2 2v4",
  ],
  up: ["M12 5l0 14", "M18 11l-6 -6", "M6 11l6 -6"],
  close: ["M18 6l-12 12", "M6 6l12 12"],
  text: ["M4 6l16 0", "M4 12l10 0", "M4 18l14 0"],
  left: ["M15 6l-6 6l6 6"],
  right: ["M9 6l6 6l-6 6"],
  down: ["M6 9l6 6l6 -6"],
  edit: ["M4 20h4l10.5 -10.5a2.828 2.828 0 1 0 -4 -4l-10.5 10.5v4", "M13.5 6.5l4 4"],
  file: [
    "M14 3v4a1 1 0 0 0 1 1h4",
    "M17 21h-10a2 2 0 0 1 -2 -2v-14a2 2 0 0 1 2 -2h7l5 5v11a2 2 0 0 1 -2 2",
    "M9 9l1 0",
    "M9 13l6 0",
    "M9 17l6 0",
  ],
  mic: [
    "M9 5a3 3 0 0 1 3 -3a3 3 0 0 1 3 3v5a3 3 0 0 1 -3 3a3 3 0 0 1 -3 -3l0 -5",
    "M5 10a7 7 0 0 0 14 0",
    "M8 21l8 0",
    "M12 17l0 4",
  ],
  camera: [
    "M5 7h1a2 2 0 0 0 2 -2a1 1 0 0 1 1 -1h6a1 1 0 0 1 1 1a2 2 0 0 0 2 2h1a2 2 0 0 1 2 2v9a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2v-9a2 2 0 0 1 2 -2",
    "M9 13a3 3 0 1 0 6 0a3 3 0 0 0 -6 0",
  ],
  talk: ["M4 10.5v3", "M8 7v10", "M12 8v8", "M16 4v16", "M20 10v4"],
  trash: [
    "M4 7l16 0",
    "M10 11l0 6",
    "M14 11l0 6",
    "M5 7l1 12a2 2 0 0 0 2 2h8a2 2 0 0 0 2 -2l1 -12",
    "M9 7v-3a1 1 0 0 1 1 -1h4a1 1 0 0 1 1 1v3",
  ],
  pin: ["M15 4.5l-4 4l-4 1.5l-1.5 1.5l7 7l1.5 -1.5l1.5 -4l4 -4", "M9 15l-4.5 4.5", "M14.5 4l5.5 5.5"],
  volume: [
    "M15 8a5 5 0 0 1 0 8",
    "M17.7 5a9 9 0 0 1 0 14",
    "M6 15h-2a1 1 0 0 1 -1 -1v-4a1 1 0 0 1 1 -1h2l3.5 -4.5a.8 .8 0 0 1 1.5 .5v14a.8 .8 0 0 1 -1.5 .5l-3.5 -4.5",
  ],
  search: ["M3 10a7 7 0 1 0 14 0a7 7 0 1 0 -14 0", "M21 21l-6 -6"],
  stop: ["M7 7h10v10h-10z"],
};

export type LineName = keyof typeof LINES;

export function Line({ name }: { name: LineName }) {
  return (
    <svg className="line" viewBox="0 0 24 24" aria-hidden="true">
      {LINES[name].map((path) => (
        <path key={path} d={path} />
      ))}
    </svg>
  );
}
