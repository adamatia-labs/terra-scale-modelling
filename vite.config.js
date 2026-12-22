import { defineConfig } from "vite";

export default defineConfig({
  // Relative base path ensures identical asset resolution on root domains
  // (https://terra-scale-modelling.web.app/) AND subpaths
  // (https://adamatia-labs.github.io/terra-scale-modelling/)
  base: "./",
});
