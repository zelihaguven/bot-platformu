import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const SERVER = "http://localhost:8000";
const PATHS = ["/api", "/static", "/bots", "/marketplace", "/page-image", "/listing-file", "/transcribe", "/speak", "/read-photo"];

// Derlenmiş hali repoda durur: ekranı açmak için Node gerekmez.
export default defineConfig({
  plugins: [react()],
  build: { outDir: "../src/bot/web/built", emptyOutDir: true },
  server: { proxy: Object.fromEntries(PATHS.map((path) => [path, SERVER])) },
});
