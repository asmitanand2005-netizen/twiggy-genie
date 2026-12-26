import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development the site runs on port 5173 and passes API calls on to the backend.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
});
