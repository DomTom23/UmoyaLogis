import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// W trybie deweloperskim zapytania /api trafiają do FastAPI (uvicorn api.app:app --port 8502).
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8502" } },
  build: { outDir: "dist", sourcemap: false },
});
