const paths = {
  arrow: "M4 12h16m-7-7 7 7-7 7",
  down: "M12 4v16m-7-7 7 7 7-7",
  next: "m9 6 6 6-6 6",
  play: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM10 8.5v7l5.5-3.5Z",
  menu: "M3 7h18M3 17h18",
  close: "M5 5l14 14M5 19 19 5",
  conflict: "M10.3 4a2 2 0 0 1 3.4 0l8 14a2 2 0 0 1-1.7 3H4a2 2 0 0 1-1.7-3zM12 9v5m0 3v.1",
  duplicate: "M9 9h12v12H9zM5 15H3V3h12v2",
  ambiguous: "M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 1 1 19 0ZM9 9a3 3 0 1 1 4.4 2.6q-1.4.6-1.4 2.4m0 3v.1",
  incomplete: "M3 10V5q0-2 2-2h3m4 0h3m4 0q2 0 2 2v3m0 4v3m0 4q0 2-2 2h-3m-4 0H9m-4 0q-2 0-2-2v-4",
  dependent: "M10 13a5 5 0 0 0 7.4.4l3-3a5 5 0 0 0-7-7L12 5M14 11a5 5 0 0 0-7.4-.4l-3 3a5 5 0 0 0 7 7L12 19",
  sparkle: "M10 4c1.1 7 2 8 9 9-7 1-7.9 2-9 9-1-7-2-8-9-9 7-1 8-2 9-9Zm9-3v6m-3-3h6",
  check: "m4 12 5 5L20 6",
};

export function SymbolIcon({ name, size = 18 }: { name: keyof typeof paths; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={paths[name]} />
    </svg>
  );
}
