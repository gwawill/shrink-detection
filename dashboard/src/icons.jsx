// Small line icons, shared by the sidebar, the top bar and (since H2) the overview's cards.
// Each is one SVG path in a 20 x 20 box, drawn in the text colour.
const ICONS = {
  grid: "M3.5 3.5h5v5h-5zM11.5 3.5h5v5h-5zM3.5 11.5h5v5h-5zM11.5 11.5h5v5h-5z",
  map: "M7.5 3.5 3 5.2v11.3l4.5-1.7 5 1.7 4.5-1.7V3.5l-4.5 1.7-5-1.7zM7.5 3.5v11.3M12.5 5.2v11.3",
  bell: "M5.5 13.5V9a4.5 4.5 0 0 1 9 0v4.5l1.5 2h-12zM8.5 17.5h3",
  trend: "M3 15l4.5-4.5 3 3L17 7M12.5 7H17v4.5",
  layers: "M10 3 17 6.5 10 10 3 6.5zM3 10l7 3.5 7-3.5M3 13.5 10 17l7-3.5",
  box: "M10 2.8 16.5 6.4v7.2L10 17.2 3.5 13.6V6.4zM3.5 6.4 10 10l6.5-3.6M10 10v7.2",
  spark:
    "M10 3l1.6 4.4L16 9l-4.4 1.6L10 15l-1.6-4.4L4 9l4.4-1.6zM15.5 14l.6 1.4 1.4.6-1.4.6-.6 1.4-.6-1.4-1.4-.6 1.4-.6z",
  chat: "M4 4.5h12v8.5H9l-3.5 3v-3H4z",
  menu: "M3.5 6h13M3.5 10h13M3.5 14h13",
  monitor: "M3 4.5h14v9H3zM7.5 16.5h5M10 13.5v3",
  sun: "M10 6.5a3.5 3.5 0 1 1 0 7 3.5 3.5 0 0 1 0-7zM10 2.5v1.5M10 16v1.5M2.5 10H4M16 10h1.5M4.7 4.7l1.1 1.1M14.2 14.2l1.1 1.1M4.7 15.3l1.1-1.1M14.2 5.8l1.1-1.1",
  moon: "M15.5 12.5A6 6 0 0 1 7.5 4.5a6 6 0 1 0 8 8z",
  // H2: the risk card's warning sign.
  warning: "M10 3.5 17.5 16.5h-15zM10 8.5v3.5M10 14.2v.1",
};

export default function Icon({ name }) {
  return (
    <svg className="icon" viewBox="0 0 20 20" aria-hidden="true">
      <path d={ICONS[name]} />
    </svg>
  );
}
