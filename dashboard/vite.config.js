// Vite runs the dashboard during development (`npm run dev`) and builds it for release
// (`npm run build`). Port 5173 is the address the API allows in its CORS settings.
//
// `host: "127.0.0.1"`: on this PC "localhost" can mean the IPv6 address ::1, and Vite then
// listens only there, so browsers that use the IPv4 address get "connection refused". Listening
// on 127.0.0.1 (where the API also listens) works for every browser.
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: { host: "127.0.0.1", port: 5173, strictPort: true },
});
