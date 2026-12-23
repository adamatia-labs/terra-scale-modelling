import fs from "node:fs";
import path from "node:path";
import { defineConfig } from "vite";

const FACTORY_OUT_WEB = process.env.TERRA_FACTORY_OUT_WEB || "/tmp/terra_factory/out_web";

const MIME_MAP = {
  ".json": "application/json; charset=utf-8",
  ".txt": "text/plain; charset=utf-8",
  ".glb": "model/gltf-binary",
  ".gltf": "model/gltf+json",
  ".bin": "application/octet-stream",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
  ".cif": "chemical/x-cif; charset=utf-8",
};

function copyDirRecursive(srcDir, destDir) {
  if (!fs.existsSync(srcDir)) return;
  fs.mkdirSync(destDir, { recursive: true });
  for (const entry of fs.readdirSync(srcDir, { withFileTypes: true })) {
    const s = path.join(srcDir, entry.name);
    const d = path.join(destDir, entry.name);
    if (entry.isDirectory()) {
      copyDirRecursive(s, d);
    } else if (entry.isFile()) {
      fs.copyFileSync(s, d);
    }
  }
}

/**
 * Zero-Local Ephemeral Asset Bridge:
 *   - Serves `/processed/*` and `/llms.txt` directly from `/tmp/terra_factory/out_web` during `vite dev`/`preview`
 *     so zero binary meshes or textures ever touch the Git repository working tree.
 *   - Emits `/tmp/terra_factory/out_web/processed` and `llms.txt` into `dist/` during `vite build` for direct
 *     upload to GitHub Pages Artifact (`actions/upload-pages-artifact`).
 */
function terraStatelessFactoryPlugin() {
  return {
    name: "terra-stateless-factory-bridge",
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const cleanUrl = (req.url || "").split("?")[0];
        let rel = null;
        if (cleanUrl.startsWith("/processed/")) {
          rel = cleanUrl.slice(1);
        } else if (cleanUrl === "/llms.txt") {
          rel = "llms.txt";
        }
        if (!rel) return next();

        const candidate = path.resolve(FACTORY_OUT_WEB, rel);
        if (!candidate.startsWith(path.resolve(FACTORY_OUT_WEB)) || !fs.existsSync(candidate)) {
          return next();
        }
        const stat = fs.statSync(candidate);
        if (!stat.isFile()) return next();

        const ext = path.extname(candidate).toLowerCase();
        res.setHeader("Content-Type", MIME_MAP[ext] || "application/octet-stream");
        res.setHeader("Content-Length", stat.size);
        res.setHeader("Access-Control-Allow-Origin", "*");
        fs.createReadStream(candidate).pipe(res);
      });
    },
    closeBundle() {
      const distDir = path.resolve(import.meta.dirname, "dist");
      const srcProcessed = path.join(FACTORY_OUT_WEB, "processed");
      if (fs.existsSync(srcProcessed)) {
        copyDirRecursive(srcProcessed, path.join(distDir, "processed"));
      }
      const srcLlms = path.join(FACTORY_OUT_WEB, "llms.txt");
      if (fs.existsSync(srcLlms)) {
        fs.copyFileSync(srcLlms, path.join(distDir, "llms.txt"));
      }
    },
  };
}

export default defineConfig({
  // Relative base path ensures identical asset resolution on root domains
  // (https://terra-scale-modelling.web.app/) AND subpaths
  // (https://adamatia-labs.github.io/terra-scale-modelling/)
  base: "./",
  plugins: [terraStatelessFactoryPlugin()],
});
