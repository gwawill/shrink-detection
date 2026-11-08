// Vite runs the dashboard during development (`npm run dev`) and builds it for release
// (`npm run build`). Port 5173 is the address the API allows in its CORS settings.
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, strictPort: true },
});
