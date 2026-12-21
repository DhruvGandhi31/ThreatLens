import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The review API runs on 127.0.0.1:8000 (python -m api). In development the screen runs on 5173 and
// forwards /api there; `npm run build` writes web/dist, which the API serves itself.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
});
